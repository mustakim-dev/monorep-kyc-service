import asyncio
import logging
from services.api.src.core.database import AsyncSessionLocal
from services.api.src.models.entities import Verification
from services.api.src.core.providers import provider_registry
from services.api.src.core.outbox_relay import outbox_relay

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("VerificationWorker")


async def handle_verification_job(payload: dict):
    application_id = payload.get("application_id")
    tenant_id = payload.get("tenant_id")
    document_type = payload.get("document_type", "PAN")

    logger.info(f"Executing external verification for application {application_id}")
    provider = provider_registry.get_provider(document_type)
    response = await provider.verify(payload.get("identity_data", {}))

    if application_id and tenant_id:
        async with AsyncSessionLocal() as session:
            verification = Verification(
                tenant_id=tenant_id,
                application_id=application_id,
                provider_id=response.provider_id,
                execution_mode=response.execution_mode,
                provider_transaction_ref=response.provider_transaction_ref,
                status=response.status,
                response_payload=response.raw_response,
            )
            session.add(verification)
            await session.commit()

    logger.info(
        f"Verification persisted: Provider={response.provider_id}, Mode={response.execution_mode}, Status={response.status}"
    )


async def run_verification_worker():
    logger.info("Starting FEONK External Verification Worker daemon...")
    outbox_relay.register_handler("kyc.verification.requested", handle_verification_job)

    while True:
        try:
            async with AsyncSessionLocal() as session:
                await outbox_relay.process_batch(session)
        except Exception as e:
            logger.error(f"Error in Verification Worker loop: {e}")
        await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(run_verification_worker())
