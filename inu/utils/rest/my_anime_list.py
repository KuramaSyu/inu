import asyncio
from typing import *
from urllib.parse import urlencode
from datetime import datetime
from pprint import pformat as pf
import logging
logging.basicConfig(format='%(asctime)s %(message)s')
import jikanpy
from enum import Enum
from copy import copy, deepcopy
from pprint import pprint

import aiohttp
import dotenv
import asyncio
from fuzzywuzzy import fuzz
from expiring_dict import ExpiringDict

from inu.core import getLogger, stopwatch

log = getLogger(__name__)


class MALAPIError(Exception):
    """Base error for a MyAnimeList API v2 request that didn't do what we wanted.

    Attributes:
    -----------
    status : Optional[int]
        the HTTP status MAL answered with (`None` if we never got that far)
    mal_message : Optional[str]
        the `message` field MAL put in its error body, if it sent one
    url : Optional[str]
        the url we asked nicely
    """

    def __init__(
        self,
        message: str,
        status: Optional[int] = None,
        url: Optional[str] = None,
        mal_message: Optional[str] = None,
    ):
        self.message = message
        self.status = status
        self.url = url
        self.mal_message = mal_message
        super().__init__(message)


class MALAPIBadRequest(MALAPIError):
    """MAL understood the request and said no anyway (bad query, unknown id, ...)."""


class MALAPIUnavailable(MALAPIError):
    """MAL was unreachable, rate limited us, or broke on their side."""


class MALRatings(Enum):
    g = "G - All Ages"
    pg = "PG - Children"
    pg_13 = "PG-13 - Teens 13 or older"
    r = "R - 17+ (violence & profanity) "
    r_plus = "R+ - Mild Nudity 17+"
    rx = "Rx - Hentai 18+"




class MALTypes(Enum):
    ANIME = 1
    MANGA = 2

class MyAnimeListAIOClient:
    """Wrapper for MyAnimeList API Endpoint"""
    client_id: str = ""
    TTL = 60*60
    TIMEOUT = 30
    # MAL is picky: q has to be at least 3 and at most 64 characters
    MIN_QUERY_LENGTH = 3
    MAX_QUERY_LENGTH = 64
    FALLBACK_QUERY_LENGTH = 50
    response_cache = ExpiringDict(ttl=TTL)


    def __init__(
        self,
        client_id: str = None,
    ):
        """A wrapper for the Non-user based mal api endpoints (-> no oauth needed)"""
        self.log = logging.getLogger(__name__)
        self.log.setLevel(logging.INFO)
        self._id = client_id or self.client_id or dotenv.dotenv_values()["ID"]
        if not self._id and not self.client_id:
            raise RuntimeError(
                "Client id has to be passed into the constructor or in the .env file under key `ID`. Consider calling `set_credentails`"
            )
        self._base_url = r"https://api.myanimelist.net/v2"
        self._session = None

    @classmethod
    def set_credentials(cls, client_id: str):
        """"set the client id"""
        cls.client_id = client_id

    @property
    def session(self) -> aiohttp.ClientSession:
        """Get AioHTTP session by creating it if it doesn't already exist"""
        if not self._session or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    async def _close_session(self) -> None:
        """Close the shared aiohttp session if we still have one open"""
        if self._session and not self._session.closed:
            await self._session.close()

    async def _make_request(
        self,
        endpoint: str,
        value: Optional[str] = None,
        optional_query: Dict[str, str] = None,
    ) -> Dict[str, Any]:
        query = None
        if value and not value.startswith("/"):
            value = "/" + value
        if optional_query:
            query = f"?{urlencode(optional_query)}"
        url = f"{self._base_url}/{endpoint}{value or ''}{query or ''}"
        json_resp: Any = None
        status: Optional[int] = None
        mal_message: Optional[str] = None
        try:
            async with self.session.get(
                url,
                headers=self.headers,
                timeout=aiohttp.ClientTimeout(total=self.TIMEOUT),
            ) as resp:
                status = resp.status
                ok = resp.ok
                try:
                    json_resp = await resp.json(encoding="utf-8")
                except (aiohttp.ContentTypeError, ValueError):
                    # MAL usually sends json, but cloudflare sometimes sends a
                    # lovingly crafted html apology instead
                    json_resp = None
                if isinstance(json_resp, dict):
                    mal_message = json_resp.get("message")
        except asyncio.TimeoutError as exc:
            raise MALAPIUnavailable(
                f"MyAnimeList took longer than {self.TIMEOUT}s to answer. "
                "Classic.",
                url=url,
            ) from exc
        except aiohttp.ClientError as exc:
            raise MALAPIUnavailable(
                f"I couldn't even reach MyAnimeList: {exc}",
                url=url,
            ) from exc
        finally:
            await self._close_session()

        self.log.debug(f"request: {url}")
        self.log.debug(f"response ({status}): {pf(json_resp)}")

        if not ok:
            detail = f"MyAnimeList answered `{status}`"
            if mal_message:
                detail += f": `{mal_message}`"
            self.log.debug(f"failed request: {url}")
            error_cls = (
                MALAPIBadRequest
                if status in (400, 401, 402, 403, 404, 405)
                else MALAPIUnavailable
            )
            raise error_cls(
                detail,
                status=status,
                url=url,
                mal_message=mal_message,
            )
        return json_resp

    @property
    def headers(self) -> Dict[str, str]:
        if not self._id:
            raise RuntimeError("Client id has to be passed into the constructor or in the .env file under key `ID`")
        return {"X-MAL-CLIENT-ID": self._id}

    async def fetch_anime(
        self,
        id: int
    ) -> Dict[str, Any]:
        """fetch an Anime by it's ID
        
        Args:
        -----
        id : int
            the mal ID of that anime
        """
        fields = (
            "id,title,main_picture,alternative_titles,"
            "start_date,end_date,synopsis,mean,rank,popularity,"
            "num_list_users,num_scoring_users,nsfw,created_at,"
            "updated_at,media_type,status,genres,my_list_status,"
            "num_episodes,start_season,broadcast,source,"
            "average_episode_duration,rating,pictures,background,"
            "related_anime,related_manga,recommendations,studios,statistics,"
            "average_episode_duration,opening_themes,ending_themes"
        )
        resp = await self._make_request(
            endpoint="anime",
            value=str(id),
            optional_query={"fields": fields}
        )
        return resp

    async def _search(self):
        pass

    async def search_anime(self, query: str, include_nsfw=True, fallback: bool = False) -> Dict[str, Any]:
        """search for anime by name

        Args:
        -----
        query : str
            the query to search for
        include_nsfw : bool
            whether to include nsfw results
        fallback : bool
            whether or not to limit the query to 50 chars
        Returns:
        --------
        Dict[str, Any]
            the response json
        Raises:
        -------
        MALAPIBadRequest
            when MAL refuses the query (too short, weird characters, ...)
        MALAPIUnavailable
            when MAL is down, slow, or rate limiting us
        """
        query = (query or "").strip()
        if len(query) < self.MIN_QUERY_LENGTH:
            raise MALAPIBadRequest(
                f"`{query}` is too short for MyAnimeList. Their search wants at "
                f"least {self.MIN_QUERY_LENGTH} characters - even if you are very "
                "confident about it."
            )
        try:
            resp = self.response_cache[query]
            return deepcopy(resp)
        except KeyError:
            pass
        if len(query) > self.MAX_QUERY_LENGTH and not fallback:
            # MAL silently caps q at 64 characters. Rather than letting it
            # reject the request, ask for the word-safe-ish first 50.
            log.warning(
                f"`{query}` is longer than the {self.MAX_QUERY_LENGTH} characters "
                f"MAL accepts; searching for the first "
                f"{self.FALLBACK_QUERY_LENGTH} characters instead"
            )
            return await self.search_anime(
                query[: self.FALLBACK_QUERY_LENGTH], include_nsfw, True
            )
        fields = (
            "id,title,main_picture,alternative_titles,"
            "start_date,end_date,synopsis,mean,rank,popularity,"
            "num_list_users,num_scoring_users,nsfw,created_at,"
            "updated_at,media_type,status,genres,my_list_status,"
            "num_episodes,start_season,broadcast,source,"
            "average_episode_duration,rating,pictures,background,"
            "related_anime,related_manga,recommendations,studios,statistics,"
            "average_episode_duration,opening_themes,ending_themes"
        )
        a = datetime.now()
        kwargs = {"nsfw": "true" if include_nsfw else "false"}
        try:
            resp = await self._make_request(
                endpoint="anime", 
                optional_query={
                    "q": query, 
                    "fields":fields, 
                    "limit":"50", 
                    **kwargs
            })
        except MALAPIBadRequest as exc:
            # MAL validates q (3-64 chars). Anime Corner names and saved
            # titles can be longer, so give it one more chance with a shorter
            # query before bothering the user with MAL's opinion.
            if fallback or len(query) <= self.FALLBACK_QUERY_LENGTH:
                raise
            log.warning(
                f"MAL rejected the query `{query}` ({exc}); retrying with the "
                f"first {self.FALLBACK_QUERY_LENGTH} characters"
            )
            return await self.search_anime(
                query[: self.FALLBACK_QUERY_LENGTH], include_nsfw, True
            )
        log.info(f"fetched {len(resp.get('data', []))} anime in {(datetime.now() - a).total_seconds():.2f}s")
        self.response_cache.ttl(query, deepcopy(resp), self.TTL)
        return deepcopy(resp)





