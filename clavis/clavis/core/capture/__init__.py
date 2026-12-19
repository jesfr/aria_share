from clavis.core.capture.base import CaptureBackend

__all__ = ["CaptureBackend"]


def build_backend(name: str, **kwargs) -> CaptureBackend:
    """Fabrique de backend, pour garder le reste du core agnostique (§4.2)."""
    if name == "rawinput":
        from clavis.core.capture.rawinput import RawInputCaptureBackend

        return RawInputCaptureBackend()
    if name == "sdl":
        from clavis.core.capture.sdl import SdlCaptureBackend

        return SdlCaptureBackend()
    if name == "replay":
        from clavis.core.capture.replay import ReplayCaptureBackend

        replay_file = kwargs.get("replay_file")
        if not replay_file:
            raise ValueError("Le backend 'replay' requiert replay_file")
        return ReplayCaptureBackend(replay_file, speed=kwargs.get("speed", 1.0))
    raise ValueError(f"Backend de capture inconnu : {name!r}")
