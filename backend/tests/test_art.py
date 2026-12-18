"""Illustrations des umas et des cartes support (paddock.art.images) : paramètres, adresse de la source, contrôles
du téléchargement (hôte, redirection, type, signature WebP, taille), cache, absences, plafonds, Retry-After,
concurrence, journal, préchargement, sauvegarde.
Aucun test n'appelle le réseau : les transports sont factices, les fichiers WebP sont fabriqués en mémoire."""

from __future__ import annotations

import asyncio
import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from paddock.art import images
from paddock.core import backup, db
from paddock.core.config import load_settings
from paddock.watch import http
from tests.support import DbTestCase

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
UMA = 100101
SUPPORT = 30001
UNKNOWN = 999999


def webp(payload: bytes = b"VP8L\x05\x00\x00\x00\x2f\x00\x00\x00\x00") -> bytes:
    """Fichier WebP factice minimal (en-tête RIFF cohérent), jamais une image du jeu."""
    body = b"WEBP" + payload
    return b"RIFF" + len(body).to_bytes(4, "little") + body


def reply(status: int = 200, body: bytes = b"", **headers: str) -> http.Response:
    return http.Response(status, {k.replace("_", "-"): v for k, v in headers.items()}, body)


def image_reply(body: bytes | None = None) -> http.Response:
    return reply(200, webp() if body is None else body, Content_Type="image/webp")


class FakeTransport:
    """Rejoue des réponses (ou des exceptions) dans l'ordre et note chaque appel."""

    def __init__(self, *replies: http.Response | Exception, delay: float = 0.0) -> None:
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []
        self.delay = delay
        self.lock = threading.Lock()

    def __call__(self, method, url, headers, body, timeout):
        with self.lock:
            self.calls.append({"method": method, "url": url, "headers": dict(headers), "timeout": timeout})
            if not self.replies:
                raise AssertionError(f"appel inattendu : {url}")
            item = self.replies.pop(0)
        if self.delay:
            time.sleep(self.delay)
        if isinstance(item, Exception):
            raise item
        return item


def config(**overrides: Any) -> images.ArtConfig:
    values = {"enabled": True, "preload": True, "per_minute": 100, "per_day": 1000}
    values.update(overrides)
    return images.ArtConfig(**values)


class ArtTestCase(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        with db.transaction(self.db_path) as conn:
            import_id = conn.execute("INSERT INTO ref_imports (source_sha256, source_size) VALUES ('x', 1)").lastrowid
            conn.execute("INSERT INTO ref_uma_cards (id, name, import_id, updated_at) VALUES (?, 'Uma A', ?, 'x')",
                         (UMA, import_id))
            conn.execute("INSERT INTO ref_uma_cards (id, name, import_id, updated_at) VALUES (?, 'Uma B', ?, 'x')",
                         (UMA + 1, import_id))
            conn.execute("INSERT INTO ref_support_cards (id, name, import_id, updated_at) VALUES (?, 'Carte', ?, 'x')",
                         (SUPPORT, import_id))
        images.reset_runtime()

    def get(self, kind: str, ref_id: int, variant: str = "thumb", transport: FakeTransport | None = None,
            now: datetime = NOW, cfg: images.ArtConfig | None = None) -> images.Served:
        return images.get_image(self.db_path, self.data_dir, kind, ref_id, variant,
                                transport=transport or FakeTransport(), now=now, config=cfg or config(),
                                hosts=images.DEFAULT_HOSTS)

    def rows(self, sql: str, params: tuple = ()) -> list:
        with db.transaction(self.db_path, write=False) as conn:
            return [tuple(r) for r in conn.execute(sql, params)]


class ParamsTest(unittest.TestCase):
    def test_closed_lists(self) -> None:
        self.assertEqual(images.check_params("uma", "100101", "thumb"), ("uma", 100101, "thumb"))
        self.assertEqual(images.check_params("support_card", "30001", "full"), ("support_card", 30001, "full"))
        for kind, ident, variant in (("skill", "1", "thumb"), ("UMA", "1", "thumb"), ("uma", "1", "stand"),
                                     ("uma", "1", "../x"), ("uma", "-1", "thumb"), ("uma", "0", "thumb"),
                                     ("uma", "1e3", "thumb"), ("uma", "１２", "thumb"), ("uma", "", "thumb"),
                                     ("uma", "12345678901", "thumb"), ("uma", "../1", "thumb"),
                                     ("uma", " 1", "thumb")):
            with self.subTest(kind=kind, ident=ident, variant=variant):
                with self.assertRaises(images.BadRequest):
                    images.check_params(kind, ident, variant)

    def test_source_url(self) -> None:
        self.assertEqual(images.source_url("uma", UMA, "thumb"),
                         f"https://assets.uma.moe/en/art/umas/{UMA}/portrait.webp")
        self.assertEqual(images.source_url("uma", UMA, "full"), f"https://assets.uma.moe/en/art/umas/{UMA}/stand.webp")
        self.assertEqual(images.source_url("support_card", 30001, "thumb"),
                         "https://assets.uma.moe/en/art/support-cards/30001/half.webp")
        self.assertEqual(images.source_url("support_card", 30001, "full"),
                         "https://assets.uma.moe/en/art/support-cards/30001/card.webp")

    def test_cache_path_stays_in_data_dir(self) -> None:
        base = Path("/donnees")
        path = images.cache_path(base, "uma", UMA, "thumb")
        self.assertEqual(path, base / "art" / "uma" / str(UMA) / "thumb.webp")
        with self.assertRaises(images.BadRequest):
            images.cache_path(base, "../uma", UMA, "thumb")
        with self.assertRaises(images.BadRequest):
            images.cache_path(base, "uma", "1/../../x", "thumb")  # type: ignore[arg-type]

    def test_allowed_hosts(self) -> None:
        self.assertEqual(images.allowed_hosts({}), frozenset({"assets.uma.moe"}))
        hosts = images.allowed_hosts({"PADDOCK_ART_HOSTS": "cdn.uma.moe, 127.0.0.1 ,localhost,intranet.local"})
        self.assertEqual(hosts, frozenset({"assets.uma.moe", "cdn.uma.moe"}))

    def test_config_from_env(self) -> None:
        cfg = images.ArtConfig.from_env({})
        self.assertTrue(cfg.enabled)
        self.assertTrue(cfg.preload)
        self.assertEqual((cfg.per_minute, cfg.per_day), (images.DEFAULT_PER_MINUTE, images.DEFAULT_PER_DAY))
        cfg = images.ArtConfig.from_env({"PADDOCK_ART_ENABLED": "false", "PADDOCK_ART_PRELOAD": "0",
                                         "PADDOCK_ART_PER_MINUTE": "5", "PADDOCK_ART_PER_DAY": "nimporte"})
        self.assertFalse(cfg.enabled)
        self.assertFalse(cfg.preload)
        self.assertEqual((cfg.per_minute, cfg.per_day), (5, images.DEFAULT_PER_DAY))


class DownloadChecksTest(unittest.TestCase):
    URL = f"https://assets.uma.moe/en/art/umas/{UMA}/portrait.webp"

    def fetch(self, *replies, url: str | None = None, hosts=images.DEFAULT_HOSTS):
        return images.fetch_image(url or self.URL, FakeTransport(*replies), hosts, NOW)

    def test_ok_and_headers(self) -> None:
        transport = FakeTransport(image_reply())
        got = images.fetch_image(self.URL, transport, images.DEFAULT_HOSTS, NOW)
        self.assertEqual(got.body, webp())
        headers = {k.lower(): v for k, v in transport.calls[0]["headers"].items()}
        self.assertEqual(set(headers), {"user-agent", "accept"})
        self.assertIn("Paddock/", headers["user-agent"])
        self.assertLessEqual(transport.calls[0]["timeout"], images.TIMEOUT)
        self.assertEqual(got.calls[0]["route"], "assets.uma.moe/umas/portrait.webp")
        self.assertIsNone(got.calls[0]["error"])

    def test_refused_urls(self) -> None:
        for url in ("http://assets.uma.moe/en/art/umas/1/portrait.webp",
                    "https://assets.uma.moe:8443/en/art/umas/1/portrait.webp",
                    "https://evil.example/en/art/umas/1/portrait.webp",
                    "https://user:pw@assets.uma.moe/x.webp",
                    "https://127.0.0.1/x.webp"):
            with self.subTest(url=url):
                with self.assertRaises(images.FetchFailed):
                    self.fetch(url=url)

    def test_redirects(self) -> None:
        # Redirection vers un hôte non autorisé : refusée, sans second appel.
        transport = FakeTransport(reply(302, Location="https://evil.example/x.webp"))
        with self.assertRaises(images.FetchFailed) as ctx:
            images.fetch_image(self.URL, transport, images.DEFAULT_HOSTS, NOW)
        self.assertIn("redirection", str(ctx.exception))
        self.assertEqual(len(transport.calls), 1)
        for location in ("http://assets.uma.moe/x.webp", "https://assets.uma.moe:444/x.webp", ""):
            with self.subTest(location=location):
                with self.assertRaises(images.FetchFailed):
                    self.fetch(reply(301, Location=location))
        # Même hôte, ou hôte ajouté par PADDOCK_ART_HOSTS : suivie.
        got = self.fetch(reply(302, Location="/en/art/umas/1/autre.webp"), image_reply())
        self.assertEqual(len(got.calls), 2)
        hosts = images.DEFAULT_HOSTS | {"cdn.uma.moe"}
        got = self.fetch(reply(307, Location="https://cdn.uma.moe/a.webp"), image_reply(), hosts=hosts)
        self.assertEqual(got.calls[1]["route"], "cdn.uma.moe/a.webp")
        # Trop de redirections.
        with self.assertRaises(images.FetchFailed):
            self.fetch(*[reply(302, Location="/x.webp")] * (images.MAX_REDIRECTS + 1))

    def test_content_checks(self) -> None:
        cases = {
            "type": reply(200, webp(), Content_Type="text/html"),
            "type absent": reply(200, webp()),
            "signature": reply(200, b"\x89PNG\r\n\x1a\n" + b"0" * 20, Content_Type="image/webp"),
            "html": reply(200, b"<!doctype html><html></html>", Content_Type="image/webp"),
            "taille RIFF": reply(200, webp()[:-2], Content_Type="image/webp"),
            "vide": reply(200, b"", Content_Type="image/webp"),
            "trop gros": reply(200, webp(b"VP8L" + b"\x00" * images.MAX_BYTES), Content_Type="image/webp"),
        }
        for name, response in cases.items():
            with self.subTest(name=name):
                with self.assertRaises(images.FetchFailed) as ctx:
                    self.fetch(response)
                self.assertFalse(isinstance(ctx.exception, images.Missing))

    def test_transport_too_large_and_network(self) -> None:
        from paddock.knowledge import fetch as doc_fetch
        for exc, word in ((doc_fetch.TooLarge("x"), "volumineuse"), (http.TransportError("x"), "injoignable"),
                          (RuntimeError("bogue"), "injoignable")):
            with self.subTest(exc=exc):
                with self.assertRaises(images.FetchFailed) as ctx:
                    self.fetch(exc)
                self.assertIn(word, str(ctx.exception))

    def test_statuses(self) -> None:
        with self.assertRaises(images.Missing):
            self.fetch(reply(404))
        with self.assertRaises(images.FetchFailed) as ctx:
            self.fetch(reply(429, Retry_After="120"))
        self.assertTrue(ctx.exception.throttled)
        self.assertEqual(ctx.exception.retry_until, NOW + timedelta(seconds=120))
        with self.assertRaises(images.FetchFailed) as ctx:
            self.fetch(reply(503))
        self.assertTrue(ctx.exception.throttled)
        with self.assertRaises(images.FetchFailed) as ctx:
            self.fetch(reply(403))
        self.assertIn("403", str(ctx.exception))
        self.assertFalse(ctx.exception.throttled)

    def test_real_transport_is_bounded(self) -> None:
        """Le transport réel est celui des documents, borné à MAX_BYTES (refus des adresses internes compris)."""
        from paddock.knowledge import fetch as doc_fetch
        from unittest import mock
        env = {k: v for k, v in os.environ.items() if k.lower() != "https_proxy"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(doc_fetch._OPENER, "open", side_effect=AssertionError("connexion ouverte")):
            with self.assertRaises(http.TransportError):
                images.art_transport("GET", "https://localhost/x.webp", {}, None, 1.0)


class CacheTest(ArtTestCase):
    def test_download_then_cache(self) -> None:
        transport = FakeTransport(image_reply())
        served = self.get("uma", UMA, transport=transport)
        self.assertEqual(served.path.read_bytes(), webp())
        self.assertEqual(served.path, self.data_dir / "art" / "uma" / str(UMA) / "thumb.webp")
        self.assertFalse(served.fallback)
        self.assertTrue(served.etag.startswith('"'))
        self.assertEqual(transport.calls[0]["url"], f"https://assets.uma.moe/en/art/umas/{UMA}/portrait.webp")
        # Second appel : aucun appel réseau (le transport n'a plus de réponse et lèverait).
        again = self.get("uma", UMA, transport=FakeTransport())
        self.assertEqual(again.path, served.path)
        self.assertEqual(again.etag, served.etag)
        self.assertEqual(self.rows("SELECT status, size FROM art_images"), [("ok", len(webp()))])
        # Journal : un appel sortant, service « art », route sans identifiant.
        self.assertEqual(self.rows("SELECT service, route, status, error FROM outbound_calls"),
                         [("art", "assets.uma.moe/umas/portrait.webp", 200, None)])
        # Pas de fichier provisoire laissé.
        self.assertEqual(sorted(p.name for p in served.path.parent.iterdir()), ["thumb.webp"])

    def test_unknown_id_never_downloads(self) -> None:
        with self.assertRaises(images.UnknownId):
            self.get("uma", UNKNOWN, transport=FakeTransport())
        with self.assertRaises(images.UnknownId):
            self.get("support_card", UMA, transport=FakeTransport())   # identifiant d'uma, pas de carte
        self.assertEqual(self.rows("SELECT COUNT(*) FROM outbound_calls"), [(0,)])

    def test_missing_is_remembered(self) -> None:
        transport = FakeTransport(reply(404))
        with self.assertRaises(images.Missing):
            self.get("support_card", SUPPORT, transport=transport)
        self.assertEqual(self.rows("SELECT status FROM art_images"), [("missing",)])
        # Quelques jours plus tard : pas redemandée.
        with self.assertRaises(images.Missing):
            self.get("support_card", SUPPORT, transport=FakeTransport(), now=NOW + timedelta(days=2))
        # Après le délai : redemandée.
        later = NOW + images.MISSING_RETRY + timedelta(minutes=1)
        served = self.get("support_card", SUPPORT, transport=FakeTransport(image_reply()), now=later)
        self.assertTrue(served.path.is_file())
        # Une absence ne compte pas comme un échec de la source.
        self.assertEqual(self.rows("SELECT consecutive_failures FROM art_settings"), [(0,)])

    def test_full_falls_back_to_thumb(self) -> None:
        transport = FakeTransport(reply(404), image_reply())
        served = self.get("uma", UMA, "full", transport=transport)
        self.assertTrue(served.fallback)
        self.assertEqual(served.path.name, "thumb.webp")
        self.assertEqual([c["url"].rsplit("/", 1)[1] for c in transport.calls], ["stand.webp", "portrait.webp"])
        again = self.get("uma", UMA, "full", transport=FakeTransport())
        self.assertTrue(again.fallback)

    def test_failure_is_visible_and_retried_later(self) -> None:
        transport = FakeTransport(reply(200, b"<html>", Content_Type="text/html"))
        with self.assertRaises(images.Unavailable) as ctx:
            self.get("uma", UMA, transport=transport)
        self.assertIn("type de contenu", str(ctx.exception))
        state = images.state(self.db_path, self.data_dir)
        self.assertEqual(state["failed"], 1)
        self.assertIn("type de contenu", state["last_error"])
        self.assertEqual(state["failures"][0]["kind"], "uma")
        # Pas de nouvel appel avant retry_at.
        with self.assertRaises(images.Unavailable):
            self.get("uma", UMA, transport=FakeTransport(), now=NOW + timedelta(minutes=5))
        # Après : nouvel essai, qui réussit et remet le compteur à zéro.
        served = self.get("uma", UMA, transport=FakeTransport(image_reply()),
                          now=NOW + images.FAILED_RETRY + timedelta(seconds=1))
        self.assertTrue(served.path.is_file())
        state = images.state(self.db_path, self.data_dir)
        self.assertEqual((state["failed"], state["cached"], state["consecutive_failures"]), (0, 1, 0))

    def test_retry_after_pauses_everything(self) -> None:
        with self.assertRaises(images.Unavailable):
            self.get("uma", UMA, transport=FakeTransport(reply(429, Retry_After="600")))
        state = images.state(self.db_path, self.data_dir, now=NOW)
        self.assertEqual(state["paused_until"], "2026-12-18T12:10:00Z")
        self.assertEqual(state["pause_reason"], "retry_after")
        # Pendant la pause : aucune autre image n'est demandée ; les images en cache restent servies.
        with self.assertRaises(images.Unavailable) as ctx:
            self.get("support_card", SUPPORT, transport=FakeTransport(), now=NOW + timedelta(minutes=5))
        self.assertIsNotNone(ctx.exception.retry_until)
        served = self.get("support_card", SUPPORT, transport=FakeTransport(image_reply()),
                          now=NOW + timedelta(minutes=11))
        self.assertTrue(served.path.is_file())
        # 503 sans Retry-After : pause par défaut.
        with self.assertRaises(images.Unavailable):
            self.get("uma", UMA + 1, transport=FakeTransport(reply(503)), now=NOW + timedelta(minutes=12))
        state = images.state(self.db_path, self.data_dir, now=NOW + timedelta(minutes=12))
        self.assertIsNotNone(state["paused_until"])

    def test_durable_failure_pauses_and_reset(self) -> None:
        now = NOW
        ids = []
        with db.transaction(self.db_path) as conn:
            for n in range(images.FAILURE_PAUSE_AFTER):
                ident = 200000 + n
                ids.append(ident)
                conn.execute("INSERT INTO ref_uma_cards (id, import_id, updated_at) VALUES (?, 1, 'x')", (ident,))
        for ident in ids:
            with self.assertRaises(images.Unavailable):
                self.get("uma", ident, transport=FakeTransport(http.TransportError("x")), now=now)
        state = images.state(self.db_path, self.data_dir, now=now)
        self.assertTrue(state["degraded"])
        self.assertEqual(state["pause_reason"], "failures")
        with self.assertRaises(images.Unavailable):
            self.get("uma", UMA, transport=FakeTransport(), now=now)
        images.reset(self.db_path)
        state = images.state(self.db_path, self.data_dir, now=now)
        self.assertEqual((state["failed"], state["degraded"], state["paused_until"]), (0, False, None))
        served = self.get("uma", UMA, transport=FakeTransport(image_reply()), now=now)
        self.assertTrue(served.path.is_file())

    def test_reset_forgets_missing_on_request(self) -> None:
        with self.assertRaises(images.Missing):
            self.get("uma", UMA, transport=FakeTransport(reply(404)))
        images.reset(self.db_path)
        self.assertEqual(images.state(self.db_path, self.data_dir)["missing"], 1)
        images.reset(self.db_path, missing=True)
        self.assertEqual(images.state(self.db_path, self.data_dir)["missing"], 0)

    def test_switches(self) -> None:
        # Interrupteur de l'instance : plus aucun appel, le cache reste servi.
        self.get("uma", UMA, transport=FakeTransport(image_reply()))
        images.set_enabled(self.db_path, False)
        self.assertTrue(self.get("uma", UMA, transport=FakeTransport()).path.is_file())
        with self.assertRaises(images.Unavailable) as ctx:
            self.get("support_card", SUPPORT, transport=FakeTransport())
        self.assertIn("coupée", str(ctx.exception))
        images.set_enabled(self.db_path, True)
        # Variable d'environnement : coupure ferme, quel que soit l'interrupteur.
        with self.assertRaises(images.Unavailable):
            self.get("support_card", SUPPORT, transport=FakeTransport(), cfg=config(enabled=False))
        self.assertFalse(images.state(self.db_path, self.data_dir, config=config(enabled=False))["fetch_allowed"])

    def test_quotas(self) -> None:
        cfg = config(per_minute=2, per_day=3)
        self.get("uma", UMA, transport=FakeTransport(image_reply()), cfg=cfg)
        self.get("uma", UMA + 1, transport=FakeTransport(image_reply()), cfg=cfg)
        with self.assertRaises(images.Unavailable) as ctx:
            self.get("support_card", SUPPORT, transport=FakeTransport(), cfg=cfg)
        self.assertIn("minute", str(ctx.exception))
        later = NOW + timedelta(minutes=2)
        self.get("support_card", SUPPORT, transport=FakeTransport(image_reply()), cfg=cfg, now=later)
        with self.assertRaises(images.Unavailable) as ctx:
            self.get("uma", UMA, "full", transport=FakeTransport(), cfg=cfg, now=later + timedelta(minutes=2))
        self.assertIn("jour", str(ctx.exception))
        # Le plafond n'est pas un échec de la source.
        self.assertEqual(images.state(self.db_path, self.data_dir)["failed"], 0)
        # Un jour plus tard, les compteurs sont purgés.
        self.get("uma", UMA, "full", transport=FakeTransport(image_reply()), cfg=cfg,
                 now=NOW + timedelta(days=1, minutes=5))
        self.assertLessEqual(self.rows("SELECT COUNT(*) FROM art_downloads")[0][0], 1)

    def test_one_download_per_image(self) -> None:
        transport = FakeTransport(image_reply(), delay=0.3)
        results: list[Any] = []

        def worker() -> None:
            try:
                results.append(self.get("uma", UMA, transport=transport))
            except Exception as exc:  # noqa: BLE001
                results.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual(len(transport.calls), 1)
        self.assertTrue(all(isinstance(r, images.Served) for r in results), results)

    def test_network_outside_write_lock(self) -> None:
        """Pendant l'appel réseau, une autre connexion peut écrire : le verrou d'écriture n'est pas tenu."""
        seen: list[bool] = []

        def transport(method, url, headers, body, timeout):
            conn = db.connect(self.db_path, timeout=0.1)
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("ROLLBACK")
                seen.append(True)
            finally:
                conn.close()
            return image_reply()

        images.get_image(self.db_path, self.data_dir, "uma", UMA, "thumb", transport=transport, now=NOW,
                         config=config(), hosts=images.DEFAULT_HOSTS)
        self.assertEqual(seen, [True])

    def test_state_and_isolation(self) -> None:
        other = self.add_account("bob")
        with db.transaction(self.db_path) as conn:
            conn.execute("INSERT INTO roster_umas (account_id, card_id, rarity, talent_level, obtained_at)"
                         " VALUES (?, ?, 3, 1, 'x')", (other, UMA))
        self.get("uma", UMA, transport=FakeTransport(image_reply()))
        state = images.state(self.db_path, self.data_dir)
        self.assertEqual(state["cached"], 1)
        self.assertEqual(state["disk_bytes"], len(webp()))
        self.assertEqual(state["allowed_hosts"], ["assets.uma.moe"])
        text = repr(state)
        self.assertNotIn("bob", text)
        self.assertNotIn("account", text)


class PreloadTest(ArtTestCase):
    def test_owned_first_then_reference(self) -> None:
        with db.transaction(self.db_path) as conn:
            conn.execute("INSERT INTO roster_supports (account_id, support_card_id, limit_break_count, level,"
                         " max_level, exp, obtained_at) VALUES (?, ?, 0, 1, 1, 0, 'x')", (self.account_id, SUPPORT))
        order = images.preload_candidates(self.db_path, self.data_dir, NOW)
        self.assertEqual(order[:2], [("support_card", SUPPORT, "thumb"), ("support_card", SUPPORT, "full")])
        self.assertIn(("uma", UMA, "thumb"), order[2:])
        self.assertNotIn(("uma", UMA, "full"), order)
        # Une image en cache ou une absence mémorisée n'est plus candidate.
        self.get("support_card", SUPPORT, transport=FakeTransport(image_reply()))
        self.assertTrue(self.get("support_card", SUPPORT, "full", transport=FakeTransport(reply(404))).fallback)
        order = images.preload_candidates(self.db_path, self.data_dir, NOW)
        self.assertNotIn(("support_card", SUPPORT, "thumb"), order)
        self.assertNotIn(("support_card", SUPPORT, "full"), order)

    def test_preload_step(self) -> None:
        transport = FakeTransport(*[image_reply() for _ in range(3)])
        outcomes = [images.preload_step(self.db_path, self.data_dir, transport=transport, now=NOW, config=config(),
                                        hosts=images.DEFAULT_HOSTS) for _ in range(4)]
        self.assertEqual(outcomes, ["ok", "ok", "ok", "idle"])
        # Coupé : rien n'est fait.
        images.set_enabled(self.db_path, False)
        self.assertEqual(images.preload_step(self.db_path, self.data_dir, transport=FakeTransport(), now=NOW,
                                             config=config(), hosts=images.DEFAULT_HOSTS), "off")

    def test_run_preload_stops_cleanly(self) -> None:
        sleeps: list[float] = []

        async def scenario() -> None:
            started = asyncio.Event()

            async def fake_sleep(seconds: float) -> None:
                sleeps.append(seconds)
                if len(sleeps) >= 3:
                    started.set()
                await asyncio.sleep(0)

            transport = FakeTransport(*[image_reply() for _ in range(3)])
            task = asyncio.create_task(images.run_preload(self.db_path, self.data_dir, transport=transport,
                                                          sleep=fake_sleep, config=config(),
                                                          hosts=images.DEFAULT_HOSTS))
            await asyncio.wait_for(started.wait(), 5)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        asyncio.run(scenario())
        self.assertGreaterEqual(len(sleeps), 3)

    def test_run_preload_disabled_returns(self) -> None:
        async def scenario() -> None:
            await asyncio.wait_for(images.run_preload(self.db_path, self.data_dir, transport=FakeTransport(),
                                                      config=config(preload=False)), 2)
        asyncio.run(scenario())


class BackupTest(ArtTestCase):
    def test_backup_leaves_cache_out(self) -> None:
        self.get("uma", UMA, transport=FakeTransport(image_reply()))
        with tempfile.TemporaryDirectory() as static:
            cfg = load_settings({"PADDOCK_DATA_DIR": str(self.data_dir), "PADDOCK_STATIC_DIR": static,
                                 "PADDOCK_SECRET_KEY": "k" * 40})
            archive = backup.backup(cfg)
        self.assertEqual([p.name for p in cfg.backup_dir.iterdir()], [archive.name])
        content = archive.read_bytes()
        self.assertNotIn(webp(), content)
        self.assertTrue((self.data_dir / "art" / "uma" / str(UMA) / "thumb.webp").is_file())


if __name__ == "__main__":
    unittest.main()
