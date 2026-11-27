"""GET /documents/{id}: authenticated download of stored fiscal documents."""

import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.config import Settings, get_settings
from core.security.deps import current_user
from database.models import Document, User
from database.session import get_session
from modules.documents.storage import (
    CONTENT_TYPES,
    DocumentIntegrityError,
    DocumentStorage,
    FileDocumentStorage,
)

router = APIRouter()


def get_document_storage(settings: Annotated[Settings, Depends(get_settings)]) -> DocumentStorage:
    return FileDocumentStorage(Path(settings.storage_dir))


@router.get("/documents/{document_id}")
def download(
    document_id: uuid.UUID,
    db: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    storage: Annotated[DocumentStorage, Depends(get_document_storage)],
    inline: bool = False,
) -> Response:
    document = db.scalar(
        select(Document).where(Document.id == document_id, Document.tenant_id == user.tenant_id)
    )
    if document is None:
        return JSONResponse({"detail": "Documento não encontrado"}, status_code=404)
    try:
        content = storage.read(document.caminho, document.sha256)
    except DocumentIntegrityError:
        return JSONResponse({"detail": "Falha de integridade do documento"}, status_code=500)
    extension = document.caminho.rsplit(".", 1)[-1]
    name = f"{document.tipo}-{document.chave_acesso or document.id}.{extension}"
    # Only the DANFSe PDF may be shown in the browser (panel preview); XMLs are always attachments.
    disposition = "inline" if inline and document.tipo == "danfse_pdf" else "attachment"
    return Response(
        content,
        media_type=CONTENT_TYPES.get(document.tipo, "application/octet-stream"),
        headers={"Content-Disposition": f'{disposition}; filename="{name}"',
                 "X-Content-SHA256": document.sha256},
    )  # fmt: skip
