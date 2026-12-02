import os
import uuid
from django.core.exceptions import ValidationError


ALLOWED_DOCUMENT_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.pdf'}
ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png'}
MAX_UPLOAD_SIZE_BYTES = 2 * 1024 * 1024  # 2 MB


def _check_magic_bytes(file_obj, ext):
    """
    Memvalidasi signature/magic bytes isi file agar file berbahaya (.html, .svg, .php, .exe)
    yang diganti ekstensinya menjadi .jpg/.png/.pdf tetap ditolak di server.
    """
    pos = file_obj.tell() if hasattr(file_obj, 'tell') else 0
    try:
        header = file_obj.read(16)
    finally:
        if hasattr(file_obj, 'seek'):
            file_obj.seek(pos)

    if not header:
        raise ValidationError("File unggahan kosong atau rusak.")

    if ext in ('.jpg', '.jpeg'):
        if not header.startswith(b'\xff\xd8\xff'):
            raise ValidationError("Isi file bukan gambar JPEG yang valid.")
    elif ext == '.png':
        if not header.startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValidationError("Isi file bukan gambar PNG yang valid.")
    elif ext == '.pdf':
        if not header.lstrip().startswith(b'%PDF-'):
            raise ValidationError("Isi file bukan dokumen PDF yang valid.")


def validate_uploaded_document(file_obj):
    if not file_obj:
        return
    if getattr(file_obj, 'size', 0) > MAX_UPLOAD_SIZE_BYTES:
        raise ValidationError("Ukuran file melebihi batas maksimal 2 MB.")
    ext = os.path.splitext(getattr(file_obj, 'name', '') or '')[1].lower()
    if ext not in ALLOWED_DOCUMENT_EXTENSIONS:
        raise ValidationError("Format berkas harus JPG, JPEG, PNG, atau PDF.")
    _check_magic_bytes(file_obj, ext)


def validate_uploaded_image(file_obj):
    if not file_obj:
        return
    if getattr(file_obj, 'size', 0) > MAX_UPLOAD_SIZE_BYTES:
        raise ValidationError("Ukuran foto melebihi batas maksimal 2 MB.")
    ext = os.path.splitext(getattr(file_obj, 'name', '') or '')[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError("Format foto harus JPG, JPEG, atau PNG.")
    _check_magic_bytes(file_obj, ext)


def safe_dokumen_upload_path(instance, filename):
    ext = os.path.splitext(filename or '')[1].lower()
    if ext not in ALLOWED_DOCUMENT_EXTENSIONS:
        ext = '.bin'
    return f"dokumen/{uuid.uuid4().hex}{ext}"


def safe_bukti_upload_path(instance, filename):
    ext = os.path.splitext(filename or '')[1].lower()
    if ext not in ALLOWED_DOCUMENT_EXTENSIONS:
        ext = '.bin'
    return f"bukti_bayar/{uuid.uuid4().hex}{ext}"
