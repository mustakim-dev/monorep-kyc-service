import asyncio
import logging
from sqlalchemy import select, update
from services.api.src.core.database import AsyncSessionLocal
from services.api.src.models.entities import Document
from services.api.src.core.ocr_engine import ocr_engine
from services.api.src.core.forensics import forensics_engine
from services.api.src.core.storage import storage_service
from services.api.src.core.outbox_relay import outbox_relay

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("OCRWorker")


async def handle_ocr_job(payload: dict):
    document_id = payload.get("document_id")
    tenant_id = payload.get("tenant_id")
    document_type = payload.get("document_type", "PAN")

    logger.info(f"Processing real OCR for document {document_id} (Type: {document_type})")

    async with AsyncSessionLocal() as session:
        doc_res = await session.execute(
            select(Document).where(Document.id == document_id, Document.tenant_id == tenant_id)
        )
        doc = doc_res.scalar_one_or_none()
        if not doc:
            logger.warning(f"Document {document_id} not found for tenant {tenant_id}")
            return

        raw_bytes = storage_service.get_bytes(doc.storage_path) if doc.storage_path else None
        if not raw_bytes:
            await session.execute(
                update(Document)
                .where(Document.id == document_id, Document.tenant_id == tenant_id)
                .values(ocr_status="failed")
            )
            await session.commit()
            logger.error(f"OCR failed: missing document bytes at {doc.storage_path}")
            return

        filename = doc.storage_path.split("/")[-1]
        result = ocr_engine.extract_from_bytes(document_type, raw_bytes, filename=filename)
        forensics = forensics_engine.analyze_image_bytes(
            image_bytes=raw_bytes,
            filename=filename,
            expected_doc_type=document_type,
        )
        ocr_data = {k: v.model_dump() for k, v in result.fields.items()}
        ocr_data["_forensics"] = forensics.model_dump()

        ocr_status = "failed" if result.extraction_failed else "completed"
        await session.execute(
            update(Document)
            .where(Document.id == document_id, Document.tenant_id == tenant_id)
            .values(
                ocr_status=ocr_status,
                ocr_model_version=result.model_version,
                ocr_confidence_score=int(result.overall_confidence * 100),
                ocr_extracted_data=ocr_data,
            )
        )
        await session.commit()

    logger.info(
        f"OCR completed for document {document_id} [Confidence: {result.overall_confidence}]"
    )


async def run_ocr_worker():
    logger.info("Starting FEONK OCR Worker daemon...")
    outbox_relay.register_handler("kyc.document.ocr.requested", handle_ocr_job)

    while True:
        try:
            async with AsyncSessionLocal() as session:
                processed = await outbox_relay.process_batch(session)
                if processed > 0:
                    logger.info(f"Dispatched {processed} outbox tasks")
        except Exception as e:
            logger.error(f"Error in OCR Worker polling loop: {e}")
        await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(run_ocr_worker())
