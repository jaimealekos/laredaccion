"""Sección Vídeo: actualización desde ESPN, YouTube y openfootball, y API."""

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx

from . import netguard, videos_sources, videos_store
from .config import VideoCompetition, VideoTeam
from .videos_sources import Video

_SEASON_INTERVAL = timedelta(hours=24)
_RECENT_INTERVAL = timedelta(minutes=30)
_RECENT_LIVE_INTERVAL = timedelta(minutes=10)
_ROUNDS_INTERVAL = timedelta(hours=24)
_STANDINGS_INTERVAL = timedelta(minutes=30)
_STANDINGS_MAX_AGE = timedelta(hours=24)
_JOB_RETRY = timedelta(minutes=30)
_LIVE_WINDOW = timedelta(hours=4)
_VIDEO_DELAY = timedelta(hours=2)
_VIDEO_MAX_PER_ROUND = 8
_VIDEO_EARLY_STEP = timedelta(minutes=30)
_VIDEO_LATE_STEP = timedelta(hours=6)
_VIDEO_EARLY_LIMIT = timedelta(hours=24)
_VIDEO_LATE_LIMIT = timedelta(days=7)
_VIDEO_SENTINEL = "9999-12-31T00:00:00+00:00"
_VIDEO_PUBLISH_MIN = timedelta(hours=1)
_VIDEO_PUBLISH_MAX = timedelta(days=7)
_CLUB_PUBLISH_MAX = timedelta(hours=72)
_CLUB_DATE_MAX = timedelta(days=3)
_CLUB_MAX_CANDIDATES = 4
# Estado que guarda cuándo cambió algún partido por última vez.
_MATCHES_CHANGED = "matches_changed"
_NEWS_DAYS = 60
_NEWS_START_DELAY = timedelta(minutes=105)
_NEWS_END_DELAY = timedelta(hours=30)
_NEWS_INTERVAL = timedelta(minutes=30)
_NEWS_MAX = 6
# Palabras enteras: «liga f» suelto también está en «La Liga fija…».
_NEWS_EXCLUDED_RE = re.compile(
    r"\b(?:femenin[oa]|liga[ -]f|juvenil|copa[ -]del[ -]rey|"
    r"youth[ -]league)\b"
)
_REQUEST_ERRORS = (
    httpx.HTTPError,
    OSError,
    netguard.FetchError,
    videos_sources.VideoSourceError,
)


@dataclass(frozen=True)
class RefreshStats:
    """Resultado de una vuelta de la sección Vídeo."""

    changed: bool
    errors: tuple[str, ...] = ()


@dataclass
class _VideoRound:
    """Memoria de una vuelta para las peticiones de vídeos."""

    network_errors: int = 0
    stopped: bool = False
    playlists: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    playlist_videos: dict[str, list[Video]] = field(default_factory=dict)


def _cause(exc: Exception) -> str:
    """Causa legible: los errores de httpx pueden venir sin texto."""
    return str(exc) or type(exc).__name__


def _iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc).isoformat()
    return value.astimezone(timezone.utc).isoformat()


def _parse_dt(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _job_due(row, now: datetime, interval: timedelta) -> bool:
    if row is None:
        return True
    attempted = _parse_dt(row["attempted_at"])
    if attempted is None:
        return True
    if not row["ok"]:
        return now >= attempted + _JOB_RETRY
    return now >= attempted + interval


class _CompetitionSchedule:
    """Trabajos de una competición con su estado y errores."""

    def __init__(self, conn, comp, client, now, site_url, errors, video_state):
        self.conn = conn
        self.comp = comp
        self.client = client
        self.now = now
        self.site_url = site_url
        self.errors = errors
        self.video_state = video_state
        self.season = videos_sources.season_for(now, comp.first_month)
        self.changed = False
        self.teams = {team.id: team for team in comp.teams}

    def run(self) -> bool:
        self._season()
        self._recent()
        self._rounds()
        self._standings()
        self._videos()
        self._news()
        return self.changed

    def _job(self, job: str, interval: timedelta, action) -> bool:
        """Lanza `action` si toca; devuelve si cambió algo y aísla sus fallos."""
        row = videos_store.get_job(self.conn, self.comp.id, job)
        if not _job_due(row, self.now, interval):
            return False
        try:
            changed = bool(action())
        except Exception as exc:
            self.errors.append(f"{self.comp.id} {job}: {_cause(exc)}")
            videos_store.mark_job_failed(
                self.conn, self.comp.id, job, self.now
            )
            return False
        self.changed = self.changed or changed
        return changed

    def _fetch_matches(self, months) -> list:
        matches = []
        for month in months:
            data = self.client.scoreboard(self.comp.espn, month)
            matches.extend(videos_sources.parse_scoreboard(data, self.season))
        return matches

    def _filter_matches(self, matches: list) -> list:
        """Con fases: solo las configuradas y sin rivales por decidir."""
        if not self.comp.stages:
            return matches
        slugs = {stage.slug for stage in self.comp.stages}
        return [
            match
            for match in matches
            if match.stage in slugs
            and match.home_id in self.teams
            and match.away_id in self.teams
        ]

    def _apply_derived_rounds(self, matches: list, stages) -> bool:
        mapping = videos_sources.derive_rounds(matches, stages)
        if not mapping:
            return False
        return videos_store.update_rounds_by_id(
            self.conn, self.comp.id, self.season, mapping
        )

    def _save_matches(self, job: str, matches: list) -> bool:
        changed = videos_store.upsert_matches(
            self.conn, self.comp.id, self.season, matches
        )
        if changed:
            videos_store.mark_job_ok(
                self.conn, self.comp.id, _MATCHES_CHANGED, self.now
            )
        videos_store.mark_job_ok(self.conn, self.comp.id, job, self.now)
        return changed

    def _season(self) -> None:
        def action() -> bool:
            fetched = self._fetch_matches(
                videos_sources.season_months(
                    self.season, self.comp.first_month
                )
            )
            matches = self._filter_matches(fetched)
            changed = self._save_matches("season", matches)
            if self.comp.stages:
                changed = (
                    self._apply_derived_rounds(matches, self.comp.stages)
                    or changed
                )
            self._report_unknown_teams(fetched)
            return changed

        self._job("season", _SEASON_INTERVAL, action)

    def _report_unknown_teams(self, matches: list) -> None:
        slugs = {stage.slug for stage in self.comp.stages}
        unknown: dict[str, str] = {}
        for match in matches:
            # Ni previas sin configurar ni los rivales por decidir que pone
            # ESPN en el cuadro hasta que se juega.
            if slugs and (match.stage not in slugs or match.state == "pre"):
                continue
            unknown[match.home_id] = match.home_name
            unknown[match.away_id] = match.away_name
        for team_id, name in unknown.items():
            if team_id not in self.teams:
                self.errors.append(
                    f"{self.comp.id}: equipo sin configurar {name} "
                    f"({team_id}): añádelo a config/videos.yaml"
                )

    def _recent(self) -> bool:
        live = videos_store.has_kickoff_between(
            self.conn, self.comp.id, self.now - _LIVE_WINDOW, self.now
        )

        def action() -> bool:
            earlier = (self.now - timedelta(days=2)).strftime("%Y%m")
            months = sorted({self.now.strftime("%Y%m"), earlier})
            matches = self._filter_matches(self._fetch_matches(months))
            changed = self._save_matches("recent", matches)
            if self.comp.stages:
                round_stages = tuple(
                    stage
                    for stage in self.comp.stages
                    if stage.round is not None
                )
                if round_stages:
                    changed = (
                        self._apply_derived_rounds(matches, round_stages)
                        or changed
                    )
            return changed

        return self._job(
            "recent",
            _RECENT_LIVE_INTERVAL if live else _RECENT_INTERVAL,
            action,
        )

    def _rounds(self) -> None:
        if not self.comp.rounds_url:
            return
        if not videos_store.matches_without_round(
            self.conn, self.comp.id, self.season
        ):
            return

        def action() -> bool:
            url = self.comp.rounds_url.format(season=self.season)
            data = self.client.rounds(url)
            mapping = videos_sources.parse_rounds(data, self.comp.teams)
            changed = videos_store.update_rounds(
                self.conn, self.comp.id, self.season, mapping
            )
            videos_store.mark_job_ok(
                self.conn,
                self.comp.id,
                "rounds",
                self.now,
                payload={"counts": Counter(map(str, mapping.values()))},
            )
            return changed

        self._job("rounds", _ROUNDS_INTERVAL, action)

    def _standings_outdated(self) -> bool:
        """¿Ha cambiado algún partido desde la última clasificación?"""
        changed = videos_store.get_job(
            self.conn, self.comp.id, _MATCHES_CHANGED
        )
        standings = videos_store.get_job(self.conn, self.comp.id, "standings")
        if changed is None or standings is None:
            return True
        return changed["attempted_at"] >= standings["attempted_at"]

    def _standings(self) -> None:
        def action() -> bool:
            data = self.client.standings(self.comp.espn)
            standings = videos_sources.parse_standings(data)
            previous = videos_store.job_payload(
                self.conn, self.comp.id, "standings"
            )
            videos_store.mark_job_ok(
                self.conn,
                self.comp.id,
                "standings",
                self.now,
                payload=standings,
            )
            return standings != previous

        self._job(
            "standings",
            _STANDINGS_INTERVAL
            if self._standings_outdated()
            else _STANDINGS_MAX_AGE,
            action,
        )

    def _videos(self) -> None:
        if self.video_state.stopped:
            return
        rows = videos_store.matches_for_videos(
            self.conn,
            self.comp.id,
            self.now - _VIDEO_DELAY,
            self.now,
            _VIDEO_MAX_PER_ROUND,
        )
        for row in rows:
            if self.video_state.stopped:
                break
            self._process_match_video(row)

    def _process_match_video(self, row) -> None:
        match_id = row["id"]
        try:
            home_team = self.teams.get(row["home_id"])
            away_team = self.teams.get(row["away_id"])
            if home_team is None or away_team is None:
                videos_store.schedule_video(
                    self.conn,
                    self.comp.id,
                    match_id,
                    row["video_tries"] or 0,
                    _VIDEO_SENTINEL,
                )
                return
            kickoff = _parse_dt(row["kickoff"])
            if kickoff is None:
                return
            fallback_link = None
            if self.comp.embed is not None:
                embed_id = self._find_embed(
                    row, home_team, away_team, kickoff
                )
            else:
                channels = self._club_channels(home_team, away_team)
                if not channels:
                    tries = int(row["video_tries"] or 0) + 1
                    videos_store.schedule_video(
                        self.conn,
                        self.comp.id,
                        match_id,
                        tries,
                        _VIDEO_SENTINEL,
                    )
                    self.video_state.network_errors = 0
                    return
                embed_id, fallback_link = self._find_club_embed(
                    row, home_team, away_team, kickoff, channels
                )
            if embed_id is not None:
                videos_store.set_embed_id(
                    self.conn, self.comp.id, match_id, embed_id
                )
                self.changed = True
                self.video_state.network_errors = 0
                return
            link_id = row["link_id"]
            if fallback_link is not None and link_id is None:
                videos_store.set_link_id(
                    self.conn, self.comp.id, match_id, fallback_link
                )
                link_id = fallback_link
                self.changed = True
            if (
                self.comp.link is not None
                and link_id is None
                and row["round"] is not None
            ):
                found_link = self._find_link(row, home_team, away_team)
                if found_link is not None:
                    videos_store.set_link_id(
                        self.conn, self.comp.id, match_id, found_link
                    )
                    self.changed = True
            tries = int(row["video_tries"] or 0) + 1
            next_at = self._next_video_time(row, kickoff)
            videos_store.schedule_video(
                self.conn, self.comp.id, match_id, tries, next_at
            )
            self.video_state.network_errors = 0
        except _REQUEST_ERRORS as exc:
            self.errors.append(
                f"{self.comp.id}: vídeo {match_id} "
                f"({row['home_name']} - {row['away_name']}): {_cause(exc)}"
            )
            try:
                videos_store.set_video_next(
                    self.conn,
                    self.comp.id,
                    match_id,
                    _iso(self.now + _JOB_RETRY),
                )
            except Exception as save_exc:
                self.errors.append(
                    f"{self.comp.id}: vídeo {match_id} estado: {save_exc}"
                )
            self.video_state.network_errors += 1
            if self.video_state.network_errors >= 2:
                self.video_state.stopped = True

    @staticmethod
    def _team_matches(parsed_name: str, team: VideoTeam) -> bool:
        normalized = videos_sources.normalize_name(parsed_name)
        return any(
            normalized == videos_sources.normalize_name(form)
            for form in team.names
        )

    def _find_embed(
        self,
        row,
        home_team: VideoTeam,
        away_team: VideoTeam,
        kickoff: datetime,
    ) -> str | None:
        embed = self.comp.embed
        query = (
            f"{home_team.names[0]} vs {away_team.names[0]} "
            f"({row['home_score']}-{row['away_score']}) resumen"
        )
        html = self.client.youtube_search(embed.handle, query)
        for video in videos_sources.parse_videos(html):
            parsed = videos_sources.match_embed_title(
                video.title, embed.suffix
            )
            if parsed is None:
                continue
            home, away, home_score, away_score = parsed
            if not self._team_matches(home, home_team):
                continue
            if not self._team_matches(away, away_team):
                continue
            if (
                home_score != row["home_score"]
                or away_score != row["away_score"]
            ):
                continue
            watch_html = self.client.youtube_watch(video.id)
            published = videos_sources.published_at(watch_html)
            if published is None:
                continue
            if (
                published < kickoff + _VIDEO_PUBLISH_MIN
                or published > kickoff + _VIDEO_PUBLISH_MAX
            ):
                continue
            embed_html = self.client.youtube_embed(video.id, self.site_url)
            if not videos_sources.embeddable(embed_html):
                continue
            return video.id
        return None

    @staticmethod
    def _club_channels(
        home_team: VideoTeam, away_team: VideoTeam
    ) -> list[tuple[str, tuple[str, ...]]]:
        entries = []
        for team, rival, is_home in (
            (home_team, away_team, True),
            (away_team, home_team, False),
        ):
            if team.channel:
                entries.append((team, rival, is_home))
        entries.sort(key=lambda item: (not item[0].featured, not item[2]))
        channels: list[tuple[str, tuple[str, ...]]] = []
        seen: set[str] = set()
        for team, rival, _is_home in entries:
            handle = str(team.channel)
            if handle in seen:
                continue
            seen.add(handle)
            channels.append((handle, rival.names))
        return channels

    @staticmethod
    def _club_published_ok(
        published: datetime, kickoff: datetime, watch_html: str
    ) -> bool:
        if videos_sources.published_is_date_only(watch_html):
            day = published.date()
            return (
                kickoff.date()
                <= day
                <= (kickoff + _CLUB_DATE_MAX).date()
            )
        return (
            kickoff + _VIDEO_PUBLISH_MIN
            <= published
            <= kickoff + _CLUB_PUBLISH_MAX
        )

    def _find_club_embed(
        self,
        row,
        home_team: VideoTeam,
        away_team: VideoTeam,
        kickoff: datetime,
        channels: list[tuple[str, tuple[str, ...]]],
    ) -> tuple[str | None, str | None]:
        fallback: str | None = None
        query = (
            f"Champions League {home_team.names[0]} "
            f"{away_team.names[0]}"
        )
        for channel, rival_names in channels:
            html = self.client.youtube_search(channel, query)
            candidates: list[tuple[str, Video]] = []
            for video in videos_sources.parse_videos(html):
                kind = videos_sources.club_title(
                    video.title,
                    rival_names,
                    row["home_score"],
                    row["away_score"],
                )
                if kind is not None:
                    candidates.append((kind, video))
            ordered = [
                video for kind, video in candidates if kind == "summary"
            ] + [
                video for kind, video in candidates if kind == "score"
            ]
            for video in ordered[:_CLUB_MAX_CANDIDATES]:
                watch_html = self.client.youtube_watch(video.id)
                published = videos_sources.published_at(watch_html)
                if published is None or not self._club_published_ok(
                    published, kickoff, watch_html
                ):
                    continue
                embed_html = self.client.youtube_embed(
                    video.id, self.site_url
                )
                if videos_sources.embeddable(embed_html):
                    return video.id, fallback
                if fallback is None:
                    fallback = video.id
        return None, fallback

    def _find_link(
        self, row, home_team: VideoTeam, away_team: VideoTeam
    ) -> str | None:
        link = self.comp.link
        if link is None or not link.playlist:
            return None
        if link.handle not in self.video_state.playlists:
            html = self.client.youtube_playlists(link.handle)
            self.video_state.playlists[link.handle] = (
                videos_sources.parse_playlists(html)
            )
        season_label = self.season.replace("-", "/")
        expected = link.playlist.format(
            round=row["round"], season=season_label
        )
        expected_key = re.sub(r"\s+", " ", expected).strip()
        playlist_id = None
        for candidate_id, title in self.video_state.playlists[link.handle]:
            if re.sub(r"\s+", " ", title).strip() == expected_key:
                playlist_id = candidate_id
                break
        if playlist_id is None:
            return None
        if playlist_id not in self.video_state.playlist_videos:
            html = self.client.youtube_playlist(playlist_id)
            self.video_state.playlist_videos[playlist_id] = (
                videos_sources.parse_videos(html)
            )
        for video in self.video_state.playlist_videos[playlist_id]:
            parsed = videos_sources.match_link_title(video.title, link.suffix)
            if parsed is None:
                continue
            home, away, home_score, away_score = parsed
            if not self._team_matches(home, home_team):
                continue
            if not self._team_matches(away, away_team):
                continue
            if (
                home_score != row["home_score"]
                or away_score != row["away_score"]
            ):
                continue
            return video.id
        return None

    def _next_video_time(self, row, kickoff: datetime) -> str:
        if self.now < kickoff + _VIDEO_EARLY_LIMIT:
            return _iso(self.now + _VIDEO_EARLY_STEP)
        # Sin jornada no se ha podido mirar la lista de LaLiga: no se cierra.
        link_pending = self.comp.link is not None and row["round"] is None
        if link_pending or self.now < kickoff + _VIDEO_LATE_LIMIT:
            return _iso(self.now + _VIDEO_LATE_STEP)
        return _VIDEO_SENTINEL

    def _news(self) -> None:
        try:
            rows = videos_store.matches_for_news(
                self.conn,
                self.comp.id,
                self.now - timedelta(days=_NEWS_DAYS),
                self.now,
            )
        except Exception as exc:
            self.errors.append(f"{self.comp.id} news: {exc}")
            return
        for row in rows:
            kickoff = _parse_dt(row["kickoff"])
            if kickoff is None:
                continue
            window_start = kickoff + _NEWS_START_DELAY
            window_end = kickoff + _NEWS_END_DELAY
            until = _parse_dt(row["news_until"])
            if until is not None:
                if until >= window_end:
                    continue
                if self.now - until < _NEWS_INTERVAL:
                    continue
            try:
                news = self._news_for(row, window_start, window_end)
                new_until = min(self.now, window_end)
                if videos_store.update_news(
                    self.conn,
                    self.comp.id,
                    row["id"],
                    news,
                    new_until,
                ):
                    self.changed = True
            except Exception as exc:
                self.errors.append(
                    f"{self.comp.id} news {row['id']}: {exc}"
                )

    def _news_for(
        self, row, window_start: datetime, window_end: datetime
    ) -> list[dict[str, str]]:
        home_team = self.teams.get(row["home_id"])
        away_team = self.teams.get(row["away_id"])
        if home_team is None or away_team is None:
            return []
        articles = videos_store.articles_in_window(
            self.conn, window_start, window_end
        )
        news: list[dict[str, str]] = []
        seen_sources: set[str] = set()
        for article in articles:
            if len(news) >= _NEWS_MAX:
                break
            title = str(article["title"] or "")
            url = str(article["url"] or "")
            if _news_excluded(title, url, self.comp.news_exclude):
                continue
            normalized = videos_sources.normalize_name(title)
            if not _has_press(normalized, home_team, self.comp.teams):
                continue
            if not _has_press(normalized, away_team, self.comp.teams):
                continue
            source_id = str(article["source_id"])
            if source_id in seen_sources:
                continue
            seen_sources.add(source_id)
            news.append(
                {
                    "source_name": str(article["source_name"]),
                    "title": title,
                    "url": url,
                }
            )
        return news


def _news_excluded(
    title: str, url: str, extra: tuple[str, ...] = ()
) -> bool:
    if _NEWS_EXCLUDED_RE.search(f"{title} {url}".casefold()) is not None:
        return True
    if not extra:
        return False
    normalized_parts = (
        videos_sources.normalize_name(title),
        videos_sources.normalize_name(url),
    )
    for word in extra:
        normalized_word = videos_sources.normalize_name(word)
        if not normalized_word:
            continue
        pattern = (
            r"(?<!\w)"
            + re.escape(normalized_word)
            + r"(?!\w)"
        )
        if any(re.search(pattern, part) for part in normalized_parts):
            return True
    return False


def _has_press(
    normalized_title: str, team: VideoTeam, all_teams: tuple[VideoTeam, ...]
) -> bool:
    for form in team.press:
        normalized_form = videos_sources.normalize_name(form)
        if not normalized_form:
            continue
        pattern = (
            r"(?<!\w)"
            + re.escape(normalized_form)
            + r"(?!\w)"
        )
        for found in re.finditer(pattern, normalized_title):
            start, end = found.span()
            covered = False
            for other in all_teams:
                if other.id == team.id:
                    continue
                for raw_name in other.names:
                    other_name = videos_sources.normalize_name(raw_name)
                    if (
                        not other_name
                        or len(other_name) <= len(normalized_form)
                        or normalized_form not in other_name
                    ):
                        continue
                    position = normalized_title.find(other_name)
                    while position != -1:
                        if (
                            position <= start
                            and position + len(other_name) >= end
                        ):
                            covered = True
                            break
                        position = normalized_title.find(
                            other_name, position + 1
                        )
                    if covered:
                        break
                if covered:
                    break
            if not covered:
                return True
    return False


def refresh(
    conn,
    competitions,
    http,
    now: datetime,
    site_url: str,
) -> RefreshStats:
    """Hace solo los trabajos que tocan en esta vuelta del ciclo."""
    if not competitions:
        return RefreshStats(False, ())
    site = site_url if site_url.endswith("/") else site_url + "/"
    client = videos_sources.VideoClient(http)
    errors: list[str] = []
    changed = False
    video_state = _VideoRound()
    for comp in competitions:
        schedule = _CompetitionSchedule(
            conn, comp, client, now, site, errors, video_state
        )
        try:
            if schedule.run():
                changed = True
        except Exception as exc:
            errors.append(f"{comp.id}: {exc}")
    return RefreshStats(changed, tuple(errors))


def _round_totals(
    conn, competition: VideoCompetition, matches_by_round: dict[int, list]
) -> dict[int, int]:
    if competition.stages:
        return {
            round_no: len(rows)
            for round_no, rows in matches_by_round.items()
        }
    payload = videos_store.job_payload(conn, competition.id, "rounds")
    totals: dict[int, int] = {}
    if isinstance(payload, dict):
        counts = payload.get("counts")
        if isinstance(counts, dict):
            for key, value in counts.items():
                try:
                    totals[int(key)] = int(value)
                except (TypeError, ValueError):
                    continue
    default_total = max(1, len(competition.teams) // 2)
    for round_no, rows in matches_by_round.items():
        if round_no not in totals:
            totals[round_no] = max(default_total, len(rows))
    return totals


def _current_round(
    conn, competition: VideoCompetition, rows
) -> int | None:
    by_round: dict[int, list] = {}
    for row in rows:
        if row["round"] is not None:
            by_round.setdefault(int(row["round"]), []).append(row)
    if not by_round:
        return None
    totals = _round_totals(conn, competition, by_round)
    played_rows = [
        row
        for row in rows
        if row["round"] is not None and row["state"] in ("post", "in")
    ]
    played_rows.sort(
        key=lambda row: (row["kickoff"], row["id"]), reverse=True
    )
    for row in played_rows:
        round_no = int(row["round"])
        played = sum(
            1
            for item in by_round[round_no]
            if item["state"] in ("post", "in")
        )
        if played * 2 >= totals[round_no]:
            return round_no
    return min(by_round)


def list_competitions(competitions) -> list[dict]:
    """Lista pública de competiciones de vídeo configuradas."""
    return [
        {"id": competition.id, "name": competition.name}
        for competition in competitions
    ]


def build_competition(conn, competition: VideoCompetition, now: datetime) -> dict:
    """Respuesta de una competición: partidos, clasificación y jornada actual."""
    season = videos_store.latest_season(conn, competition.id)
    if season is None:
        season = videos_sources.season_for(now, competition.first_month)
    rows = videos_store.list_matches(conn, competition.id, season)
    standings = videos_store.job_payload(
        conn, competition.id, "standings"
    )
    if not isinstance(standings, list):
        standings = []

    names = {team.id: team.name for team in competition.teams}
    standings = [
        {**item, "team": names.get(item["team_id"], item["team"])}
        for item in standings
    ]

    logos: dict[str, str] = {}
    for item in standings:
        if isinstance(item, dict):
            team_id = str(item.get("team_id") or "")
            logo = item.get("logo")
            if team_id and isinstance(logo, str) and logo:
                logos.setdefault(team_id, logo)
    for row in rows:
        if row["home_logo"]:
            logos.setdefault(row["home_id"], row["home_logo"])
        if row["away_logo"]:
            logos.setdefault(row["away_id"], row["away_logo"])

    teams: dict[str, dict] = {}
    for team in competition.teams:
        teams[team.id] = {
            "id": team.id,
            "name": team.name,
            "logo": logos.get(team.id),
            "featured": bool(team.featured),
        }
    # Sin configurar: el nombre más reciente que dé ESPN.
    for row in sorted(rows, key=lambda item: item["kickoff"]):
        for team_id, name in (
            (row["home_id"], row["home_name"]),
            (row["away_id"], row["away_name"]),
        ):
            if team_id not in names:
                teams[team_id] = {
                    "id": team_id,
                    "name": name,
                    "logo": logos.get(team_id),
                    "featured": False,
                }
    for item in standings:
        if not isinstance(item, dict):
            continue
        team_id = str(item.get("team_id") or "")
        if team_id and team_id not in teams:
            teams[team_id] = {
                "id": team_id,
                "name": str(item.get("team") or team_id),
                "logo": logos.get(team_id),
                "featured": False,
            }
    team_list = sorted(
        teams.values(),
        key=lambda item: videos_sources.normalize_name(item["name"]),
    )

    matches_payload = []
    for row in rows:
        matches_payload.append(
            {
                "id": row["id"],
                "round": row["round"],
                "kickoff": row["kickoff"],
                "time_valid": bool(row["time_valid"]),
                "state": row["state"],
                "status": row["status"],
                "home_id": row["home_id"],
                "away_id": row["away_id"],
                "home_score": row["home_score"],
                "away_score": row["away_score"],
                "goals": json.loads(row["goals_json"]),
                "embed_id": row["embed_id"],
                "link_id": row["link_id"],
                "news": json.loads(row["news_json"]),
            }
        )
    round_names = {
        str(stage.round): stage.name
        for stage in competition.stages
        if stage.round is not None and stage.name
    }
    return {
        "id": competition.id,
        "name": competition.name,
        "season": season,
        "current_round": _current_round(conn, competition, rows),
        "round_names": round_names,
        "embed_label": (
            competition.embed.label
            if competition.embed is not None
            else None
        ),
        "link_label": (
            competition.link.label if competition.link is not None else None
        ),
        "teams": team_list,
        "standings": standings,
        "matches": matches_payload,
    }
