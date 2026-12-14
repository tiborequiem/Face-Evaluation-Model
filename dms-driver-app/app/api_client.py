"""HTTPX client wrapping the Phase 1 FastAPI /api/auth/* and /api/sessions/* endpoints."""

from __future__ import annotations

import threading
from typing import Any, Optional

import httpx

from app.config import get_api_base_url


class DriverApiClient:
    """Thread-safe synchronous httpx client used by GUI workers."""

    def __init__(self, base_url: Optional[str] = None, timeout: float = 10.0) -> None:
        self.base_url = (base_url or get_api_base_url()).rstrip("/")
        self.timeout = timeout
        self._thread_local = threading.local()

    def _get_client(self) -> httpx.Client:
        client = getattr(self._thread_local, "client", None)
        if client is None or client.is_closed or float(client.timeout.read or 0) != float(self.timeout):
            client = httpx.Client(timeout=httpx.Timeout(self.timeout, connect=2.5))
            self._thread_local.client = client
        return client

    @staticmethod
    def _extract_error(resp: httpx.Response) -> str:
        try:
            body = resp.json()
            if isinstance(body, dict) and "detail" in body:
                detail = body["detail"]
                if isinstance(detail, str):
                    return detail
                if isinstance(detail, list):
                    msgs = [str(item.get("msg", item)) for item in detail if isinstance(item, dict)]
                    if msgs:
                        return "; ".join(msgs)
        except Exception:
            pass
        return f"Server returned HTTP {resp.status_code}."

    def _request(
        self,
        method: str,
        path: str,
        json_payload: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        try:
            client = self._get_client()
            resp = client.request(method, url, json=json_payload)
            if 200 <= resp.status_code < 300:
                return {"ok": True, "status": resp.status_code, "data": resp.json(), "message": None}
            return {
                "ok": False,
                "status": resp.status_code,
                "data": None,
                "message": self._extract_error(resp),
            }
        except httpx.HTTPError as exc:
            return {
                "ok": False,
                "status": 0,
                "data": None,
                "message": f"Backend unreachable at {self.base_url}: {exc}",
            }

    def login(self, email: str, password: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/auth/login",
            {"email": email.strip(), "password": password},
        )

    def list_employers(self) -> dict[str, Any]:
        return self._request("GET", "/api/auth/employers")

    def get_user_profile(self, user_id: int) -> dict[str, Any]:
        return self._request("GET", f"/api/auth/users/{int(user_id)}")

    def signup_driver(
        self,
        *,
        email: str,
        password: str,
        full_name: str,
        license_number: Optional[str],
        years_experience: int,
        face_embedding: list[float],
        employer_id: Optional[int] = None,
        profile_image: Optional[str] = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "email": email.strip(),
            "password": password,
            "full_name": full_name.strip(),
            "license_number": license_number.strip() if license_number else None,
            "years_experience": int(years_experience),
            "face_embedding": face_embedding,
        }
        if employer_id is not None:
            payload["employer_id"] = int(employer_id)
        if profile_image:
            payload["profile_image"] = profile_image
        return self._request("POST", "/api/auth/driver/signup", payload)

    def update_driver_profile(
        self,
        driver_id: int,
        *,
        full_name: Optional[str] = None,
        license_number: Optional[str] = None,
        years_experience: Optional[int] = None,
        profile_image: Optional[str] = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if full_name is not None:
            payload["full_name"] = full_name.strip()
        if license_number is not None:
            payload["license_number"] = license_number.strip() or None
        if years_experience is not None:
            payload["years_experience"] = int(years_experience)
        if profile_image is not None:
            payload["profile_image"] = profile_image
        return self._request("PUT", f"/api/auth/driver/{int(driver_id)}/profile", payload)

    def add_driver_employer(
        self, driver_id: int, employer_id: int, make_primary: bool = True
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/api/auth/driver/{int(driver_id)}/employers",
            {"employer_id": int(employer_id), "make_primary": bool(make_primary)},
        )

    def remove_driver_employer(self, driver_id: int, employer_id: int) -> dict[str, Any]:
        return self._request(
            "DELETE",
            f"/api/auth/driver/{int(driver_id)}/employers/{int(employer_id)}",
        )

    def verify_face(self, driver_id: int, face_embedding: list[float]) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/auth/verify-face",
            {"driver_id": int(driver_id), "face_embedding": face_embedding},
        )

    def start_session(
        self,
        driver_id: int,
        face_embedding: Optional[list[float]] = None,
        notes: Optional[str] = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"driver_id": int(driver_id)}
        if face_embedding is not None:
            payload["face_embedding"] = face_embedding
        if notes:
            payload["notes"] = notes
        return self._request("POST", "/api/sessions/start", payload)

    def post_events(self, session_id: str, events: list[dict[str, Any]]) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/api/sessions/{session_id}/events",
            {"events": events},
        )

    def post_identity_check(
        self,
        session_id: str,
        face_embedding: Optional[list[float]] = None,
        face_detected: bool = True,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"face_detected": bool(face_detected)}
        if face_detected and face_embedding is not None:
            payload["face_embedding"] = face_embedding
        return self._request("POST", f"/api/sessions/{session_id}/identity-check", payload)

    def end_session(self, session_id: str, notes: Optional[str] = None) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if notes:
            payload["notes"] = notes
        return self._request("POST", f"/api/sessions/{session_id}/end", payload)

    def list_driver_sessions(self, driver_id: int) -> dict[str, Any]:
        return self._request("GET", f"/api/sessions/driver/{int(driver_id)}")
