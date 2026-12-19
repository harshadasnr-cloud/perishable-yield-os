
"""Central registry for all application database models."""

from app.models.identity import User, Merchant, MerchantMembership, Store
from app.models.consumer import Consumer, ConsumerConsent
from app.models.capacity import CapacityResource, CapacityWindow, CapacityAllocation
from app.models.offer import FlashOffer
from app.models.reservation import Reservation
from app.models.payment import PaymentTransaction, PaymentRefund
from app.models.movie import (
    Movie, Cinema, MovieShowtime, MovieSeat, MovieBooking, MovieBookingSeat,
    MovieSeatLock, MoviePayment, MovieRefund,
)
from app.models.agent import AgentRun, AgentDecisionTrace
from app.models.audit import AuditLog
from app.models.feedback import ConsumerFeedback
from app.models.email_otp import (
    UserEmailAlias,
    AuthEmailOtpChallenge,
    AuthEmailOutbox,
    AuthEmailOtpActiveEmailClaim,
    AuthRateLimitEvent,
)
from app.models.push_device import ConsumerPushDevice
