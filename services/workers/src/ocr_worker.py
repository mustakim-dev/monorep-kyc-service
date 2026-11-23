import asyncio
import logging
from sqlalchemy import select, update
from services.api.src.core.database import AsyncSessionLocal
from services.api.src.models.entities import Document, OutboxMessage, OutboxStatus
from services.api.src.core.ocr_engine import ocr_engine
from services.api.src.core.outbox_relay import outbox_relay

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("OCRWorker")

async def handle_ocr_job(payload: dict):
    document_id = payload.get("document_id")
    application_id = payload.get("application_id")
    tenant_id = payload.get("tenant_id")
    document_type = payload.get("document_type", "PAN")

    logger.info(f"Processing OCR for document {document_id} (Type: {document_type})")

    # Simulated OCR extraction text based on document type
    if document_type.upper() == "PAN":
        sample_text = """
        INCOME TAX DEPARTMENT
        GOVT OF INDIA
        ABCDE1234F
        RAHUL KUMAR SHARMA
        DATE OF BIRTH: 15/08/1990
        """
    else:
        sample_text = """
        PASSPORT
        REPUBLIC OF INDIA
        P1234567
        DATE OF BIRTH: 22/11/1995
        """

    result = ocr_engine.extract(document_type, sample_text)

    # Persist extraction results into database
    async with AsyncSessionLocal() as session:
        stmt = (
            update(Document)
            .where(Document.id == document_id, Document.tenant_id == tenant_id)
            .values(
                ocr_status="completed",
                ocr_model_version=result.model_version,
                ocr_confidence_score=int(result.overall_confidence * 100),
                ocr_extracted_data={k: v.dict() for k, v in result.fields.items()}
            )
        )
        await session.execute(stmt)
        await session.commit()

    logger.info(f"OCR successfully completed for document {document_id} [Confidence: {result.overall_confidence}]")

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
