"""ORM model registry — imports every model so Base.metadata is fully populated.

Alembic's autogenerate and the application both rely on this module being
imported before any metadata inspection or migration run.
"""

from app.models.agent import AgentDecisionTrace, AgentRun
from app.models.audit import AuditLog
from app.models.capacity import CapacityAllocation, CapacityResource, CapacityWindow
from app.models.consumer import Consumer, ConsumerConsent
from app.models.feedback import ConsumerFeedback
from app.models.identity import Merchant, MerchantMembership, Store, User
from app.models.offer import FlashOffer
from app.models.payment import PaymentRefund, PaymentTransaction
from app.models.reservation import Reservation

__all__ = [
    "User",
    "Merchant",
    "MerchantMembership",
    "Store",
    "Consumer",
    "ConsumerConsent",
    "CapacityResource",
    "CapacityWindow",
    "CapacityAllocation",
    "FlashOffer",
    "Reservation",
    "PaymentTransaction",
    "PaymentRefund",
    "ConsumerFeedback",
    "AgentRun",
    "AgentDecisionTrace",
    "AuditLog",
]
