from pathlib import Path

from backend.app.core.config import get_settings


def user_upload_directory(user_id: str) -> Path | None:
    root = Path(get_settings().UPLOAD_DIR).resolve()
    directory = (root / user_id).resolve()
    return directory if directory.parent == root and directory.name == user_id else None


def legacy_resume_path(user_id: str, filename: str) -> Path | None:
    directory = user_upload_directory(user_id)
    if directory is None or not filename:
        return None
    path = Path(filename).resolve()
    return path if path.parent == directory else None


def delete_user_uploads(user_id: str) -> None:
    directory = user_upload_directory(user_id)
    if directory is None or not directory.is_dir():
        return
    for path in directory.iterdir():
        version, separator, _ = path.name.partition("_")
        if separator and version.startswith("v") and version[1:].isdecimal() and path.suffix.lower() == ".pdf":
            if path.is_file() or path.is_symlink():
                path.unlink(missing_ok=True)
    if not any(directory.iterdir()):
        directory.rmdir()
