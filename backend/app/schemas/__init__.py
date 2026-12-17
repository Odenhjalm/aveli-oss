from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Annotated, Any, Dict, List, Literal, Optional

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
    model_serializer,
)
from uuid import UUID
from .special_offer_purchase_quote import SpecialOfferPurchaseQuote, EducationPackageQuoteV3

from .billing import (
    SubscriptionCheckoutResponse as SubscriptionCheckoutResponse,
    SubscriptionInterval as SubscriptionInterval,
    SubscriptionSessionRequest as SubscriptionSessionRequest,
)
from .marketing import (  # noqa: F401
    ConsentDecisionRequest as ConsentDecisionRequest,
    ConsentDecisionResponse as ConsentDecisionResponse,
    ConsentLedgerDay as ConsentLedgerDay,
    ConsentLedgerSummaryResponse as ConsentLedgerSummaryResponse,
    ConsentLedgerTotals as ConsentLedgerTotals,
    ConversionSignalRequest as ConversionSignalRequest,
    ConversionSignalResponse as ConversionSignalResponse,
    ConversionSignalRevokeResponse as ConversionSignalRevokeResponse,
    MarketingConversionSignal as MarketingConversionSignal,
)
from .checkout import (
    CheckoutCreateRequest as CheckoutCreateRequest,
    CheckoutCreateResponse as CheckoutCreateResponse,
    CheckoutType as CheckoutType,
)
from .classrooms import (  # noqa: F401
    BookingCalendarAdvisoryLevel as BookingCalendarAdvisoryLevel,
    BookingCalendarAdvisoryMetadata as BookingCalendarAdvisoryMetadata,
    BookingCalendarBlock as BookingCalendarBlock,
    BookingCalendarOwnership as BookingCalendarOwnership,
    BookingCalendarProjection as BookingCalendarProjection,
    BookingCalendarViewMode as BookingCalendarViewMode,
    BookingCalendarVisibilityLevel as BookingCalendarVisibilityLevel,
    ClassroomAccessAuthoritySource as ClassroomAccessAuthoritySource,
    ClassroomAccessDecision as ClassroomAccessDecision,
    ClassroomAccessResponse as ClassroomAccessResponse,
    ClassroomAccessRole as ClassroomAccessRole,
    ClassroomAuthorizedCourse as ClassroomAuthorizedCourse,
    ClassroomConversationAuthorDisplayProjection as ClassroomConversationAuthorDisplayProjection,
    ClassroomConversationMessageProjection as ClassroomConversationMessageProjection,
    ClassroomConversationMessageResponse as ClassroomConversationMessageResponse,
    ClassroomConversationPostMessageRequest as ClassroomConversationPostMessageRequest,
    ClassroomConversationProjection as ClassroomConversationProjection,
    ClassroomConversationReadStateRequest as ClassroomConversationReadStateRequest,
    ClassroomConversationReadStateResponse as ClassroomConversationReadStateResponse,
    ClassroomConversationReasonRequest as ClassroomConversationReasonRequest,
    ClassroomConversationSummaryProjection as ClassroomConversationSummaryProjection,
    ClassroomCourseMaterialItem as ClassroomCourseMaterialItem,
    ClassroomCourseMaterialProjection as ClassroomCourseMaterialProjection,
    ClassroomEntryPlaceholder as ClassroomEntryPlaceholder,
    ClassroomIdentityProjection as ClassroomIdentityProjection,
    ClassroomGatheringSummary as ClassroomGatheringSummary,
    GatheringAudienceDefinitionStatus as GatheringAudienceDefinitionStatus,
    GatheringAudienceDefinitionSummary as GatheringAudienceDefinitionSummary,
    AudienceResolutionStatus as AudienceResolutionStatus,
    GatheringAudienceType as GatheringAudienceType,
    GatheringAudienceResolutionSummary as GatheringAudienceResolutionSummary,
    GatheringRecordingLineageProjectionItem as GatheringRecordingLineageProjectionItem,
    EligibleClassroomProjectionItem as EligibleClassroomProjectionItem,
    EligibleClassroomProjectionStatus as EligibleClassroomProjectionStatus,
    EligibleClassroomProjectionSummary as EligibleClassroomProjectionSummary,
    GatheringEligibleClassroomSummary as GatheringEligibleClassroomSummary,
    GatheringEligibleLearnerSummary as GatheringEligibleLearnerSummary,
    GatheringIdentitySummary as GatheringIdentitySummary,
    GatheringLifecycleStatus as GatheringLifecycleStatus,
    ClassroomRecordingProjection as ClassroomRecordingProjection,
    ClassroomTimelyAreaProjection as ClassroomTimelyAreaProjection,
    ClassroomTimelyAreaReasonCode as ClassroomTimelyAreaReasonCode,
    ClassroomTimelyAreaVisibility as ClassroomTimelyAreaVisibility,
    ClassroomTimelyEventKind as ClassroomTimelyEventKind,
    ClassroomTimelyEventProjection as ClassroomTimelyEventProjection,
    ClassroomTimelyEventState as ClassroomTimelyEventState,
    ClassroomRoomOccupancyProjection as ClassroomRoomOccupancyProjection,
    ClassroomRoomOccupancyReasonCode as ClassroomRoomOccupancyReasonCode,
    ClassroomRoomOccupancyState as ClassroomRoomOccupancyState,
    ClassroomWaitingRoomParticipantReadiness as ClassroomWaitingRoomParticipantReadiness,
    ClassroomWaitingRoomProjection as ClassroomWaitingRoomProjection,
    ClassroomWaitingRoomReadinessItem as ClassroomWaitingRoomReadinessItem,
    ClassroomWaitingRoomReadinessState as ClassroomWaitingRoomReadinessState,
    ClassroomWaitingRoomState as ClassroomWaitingRoomState,
    StudioClassroomLiveAction as StudioClassroomLiveAction,
    StudioClassroomLiveLifecycleActionRequest as StudioClassroomLiveLifecycleActionRequest,
    StudioClassroomLiveLifecycleActionResponse as StudioClassroomLiveLifecycleActionResponse,
    StudioClassroomRecordingAction as StudioClassroomRecordingAction,
    StudioClassroomRecordingControlProjection as StudioClassroomRecordingControlProjection,
    StudioClassroomRecordingControlRequest as StudioClassroomRecordingControlRequest,
    StudioClassroomRecordingControlResponse as StudioClassroomRecordingControlResponse,
    StudioClassroomRecordingStatus as StudioClassroomRecordingStatus,
    StudioTeacherReplayPreparationProjection as StudioTeacherReplayPreparationProjection,
    StudioTeacherReplayPreparationResponse as StudioTeacherReplayPreparationResponse,
    StudioTeacherReplayPreparationState as StudioTeacherReplayPreparationState,
    StudioClassroomNotificationIntentCancelRequest as StudioClassroomNotificationIntentCancelRequest,
    StudioClassroomNotificationIntentItem as StudioClassroomNotificationIntentItem,
    StudioClassroomNotificationIntentProjection as StudioClassroomNotificationIntentProjection,
    StudioClassroomNotificationIntentRequest as StudioClassroomNotificationIntentRequest,
    StudioClassroomNotificationIntentResponse as StudioClassroomNotificationIntentResponse,
    StudioClassroomNotificationIntentState as StudioClassroomNotificationIntentState,
    StudioClassroomNotificationIntentStatus as StudioClassroomNotificationIntentStatus,
    StudioClassroomNotificationIntentType as StudioClassroomNotificationIntentType,
    ClassroomLiveConversationAuthoringProjection,  # noqa: F401
    ClassroomLiveConversationModerationProjection,  # noqa: F401
    ClassroomGatheringCountdownProjection as ClassroomGatheringCountdownProjection,
    ClassroomLessonEndStateProjection as ClassroomLessonEndStateProjection,
    ClassroomLivePreliveWindowProjection as ClassroomLivePreliveWindowProjection,
    ClassroomLiveWaitingStateProjection as ClassroomLiveWaitingStateProjection,
    ClassroomLiveProjection as ClassroomLiveProjection,
    ClassroomLiveState as ClassroomLiveState,
    ClassroomLiveReasonCode as ClassroomLiveReasonCode,
    ClassroomLiveJoinFunnelAck as ClassroomLiveJoinFunnelAck,
    ClassroomLiveJoinFunnelEvent as ClassroomLiveJoinFunnelEvent,
    ClassroomLiveJoinFunnelEventType as ClassroomLiveJoinFunnelEventType,
    ClassroomLiveConversationSocketTicketResponse as ClassroomLiveConversationSocketTicketResponse,
    ClassroomProviderTokenResponse as ClassroomProviderTokenResponse,
    ClassroomReplayItem as ClassroomReplayItem,
    ClassroomReplayProjection as ClassroomReplayProjection,
    ClassroomSessionLifecycleEventSummary as ClassroomSessionLifecycleEventSummary,
    ClassroomCTA as ClassroomCTA,
    ClassroomJoinAction as ClassroomJoinAction,
    ClassroomJoinPresenceIndicator as ClassroomJoinPresenceIndicator,
    ClassroomEntryView as ClassroomEntryView,
    ClassroomLifecycleState as ClassroomLifecycleState,
    TeacherCourseFamilyActivateClassroomAction as TeacherCourseFamilyActivateClassroomAction,
    TeacherCourseFamilyOpenClassroomAction as TeacherCourseFamilyOpenClassroomAction,
    TeacherCourseFamilyOperationalAction as TeacherCourseFamilyOperationalAction,
    TeacherCourseFamilyOperationalIndexItem as TeacherCourseFamilyOperationalIndexItem,
    TeacherCourseFamilyOperationalIndexResponse as TeacherCourseFamilyOperationalIndexResponse,
    TeacherCourseFamilyOperationalState as TeacherCourseFamilyOperationalState,
    ClassroomNextGatheringProjection as ClassroomNextGatheringProjection,
    LearnerClassroomGatheringProjectionItem as LearnerClassroomGatheringProjectionItem,
    SharedGatheringBroadcastProjectionItem as SharedGatheringBroadcastProjectionItem,
    ClassroomScheduleSummary as ClassroomScheduleSummary,
    ClassroomSessionLifecycleActionState as ClassroomSessionLifecycleActionState,
    ClassroomSessionSummary as ClassroomSessionSummary,
    ClassroomTeacherBoardAvatarProjection as ClassroomTeacherBoardAvatarProjection,
    ClassroomTeacherBoardProjection as ClassroomTeacherBoardProjection,
    ClassroomTeacherBoardTeacherProjection as ClassroomTeacherBoardTeacherProjection,
    StudioClassroomCreateRequest as StudioClassroomCreateRequest,
    StudioClassroomCreateResponse as StudioClassroomCreateResponse,
    StudioClassroomGatheringCancelRequest as StudioClassroomGatheringCancelRequest,
    StudioClassroomGatheringMutationResponse as StudioClassroomGatheringMutationResponse,
    StudioClassroomGatheringRequest as StudioClassroomGatheringRequest,
    StudioClassroomResponse as StudioClassroomResponse,
    StudioClassroomSessionCreateRequest as StudioClassroomSessionCreateRequest,
    StudioClassroomSessionCreateResponse as StudioClassroomSessionCreateResponse,
    StudioGatheringAudienceConfirmationRequest as StudioGatheringAudienceConfirmationRequest,
    StudioGatheringAudienceCourseFamilyOption as StudioGatheringAudienceCourseFamilyOption,
    StudioGatheringAudienceDefinitionRequest as StudioGatheringAudienceDefinitionRequest,
    StudioGatheringAudienceDifference as StudioGatheringAudienceDifference,
    StudioGatheringAudienceDifferenceLearner as StudioGatheringAudienceDifferenceLearner,
    StudioGatheringAudienceGroupOption as StudioGatheringAudienceGroupOption,
    StudioGatheringAudienceGroupSelector as StudioGatheringAudienceGroupSelector,
    StudioGatheringAudienceOptionsResponse as StudioGatheringAudienceOptionsResponse,
    StudioGatheringAudiencePreviewClassroom as StudioGatheringAudiencePreviewClassroom,
    StudioGatheringAudiencePreviewRequest as StudioGatheringAudiencePreviewRequest,
    StudioGatheringAudiencePreviewResponse as StudioGatheringAudiencePreviewResponse,
    StudioGatheringAudienceSelectionRequest as StudioGatheringAudienceSelectionRequest,
    StudioAudienceResolutionMutationResponse as StudioAudienceResolutionMutationResponse,
    StudioAudienceResolutionRequest as StudioAudienceResolutionRequest,
    StudioAudienceResolutionResponse as StudioAudienceResolutionResponse,
    StudioEligibleClassroomProjectionResponse as StudioEligibleClassroomProjectionResponse,
    StudioGatheringCancelRequest as StudioGatheringCancelRequest,
    StudioGatheringIdentityMutationResponse as StudioGatheringIdentityMutationResponse,
    StudioGatheringIdentityRequest as StudioGatheringIdentityRequest,
    StudioGatheringIdentityResponse as StudioGatheringIdentityResponse,
    StudioClassroomSessionLifecycleActionRequest as StudioClassroomSessionLifecycleActionRequest,
    StudioClassroomSessionLifecycleActionResponse as StudioClassroomSessionLifecycleActionResponse,
    StudioCourseMaterialPublishRequest as StudioCourseMaterialPublishRequest,
    StudioCourseMaterialPublishResponse as StudioCourseMaterialPublishResponse,
    StudioCourseMaterialTeacherItem as StudioCourseMaterialTeacherItem,
    StudioCourseMaterialTeacherProjection as StudioCourseMaterialTeacherProjection,
    StudioCourseMaterialTeacherProjectionResponse as StudioCourseMaterialTeacherProjectionResponse,
    StudioCourseMaterialUpdateRequest as StudioCourseMaterialUpdateRequest,
    StudioCourseMaterialUploadUrlRequest as StudioCourseMaterialUploadUrlRequest,
    StudioCourseMaterialUploadUrlResponse as StudioCourseMaterialUploadUrlResponse,
    StudioReplayPublishRequest as StudioReplayPublishRequest,
    StudioReplayPublishResponse as StudioReplayPublishResponse,
    StudioReplayTeacherItem as StudioReplayTeacherItem,
    StudioReplayTeacherProjection as StudioReplayTeacherProjection,
    StudioReplayTeacherProjectionResponse as StudioReplayTeacherProjectionResponse,
    StudioTeacherBoardPublishRequest as StudioTeacherBoardPublishRequest,
    StudioTeacherBoardPublishResponse as StudioTeacherBoardPublishResponse,
    StudioTeacherBoardRemoveResponse as StudioTeacherBoardRemoveResponse,
)
from .course_entry_summary import (
    CourseEntrySummary as CourseEntrySummary,
    CourseEntrySummaryCover as CourseEntrySummaryCover,
    CourseEntrySummaryCTA as CourseEntrySummaryCTA,
    CourseEntrySummaryCTAAction as CourseEntrySummaryCTAAction,
)
from .direct_access_grants import (
    DirectAccessGrantCreatedEnrollment as DirectAccessGrantCreatedEnrollment,
    DirectAccessGrantExistingEnrollment as DirectAccessGrantExistingEnrollment,
    DirectAccessGrantMembershipResult as DirectAccessGrantMembershipResult,
    DirectAccessGrantRequest as DirectAccessGrantRequest,
    DirectAccessGrantResponse as DirectAccessGrantResponse,
)
from .invitations import (
    CreateInvitationRequest as CreateInvitationRequest,
    InvitationActivationRequest as InvitationActivationRequest,
    InvitationResponse as InvitationResponse,
    RedeemInvitationRequest as RedeemInvitationRequest,
    RedeemResponse as RedeemResponse,
)
from .memberships import (
    MembershipRecord as MembershipRecord,
    MembershipResponse as MembershipResponse,
)
from .referrals import (
    ReferralCodeCreateRequest as ReferralCodeCreateRequest,
    ReferralCodeCreateResponse as ReferralCodeCreateResponse,
    ReferralCodeRecord as ReferralCodeRecord,
    ReferralRedeemRequest as ReferralRedeemRequest,
    ReferralRedeemResponse as ReferralRedeemResponse,
)
from .teacher_operations import (
    SourceProvenance as SourceProvenance,
    TeacherAttentionItem as TeacherAttentionItem,
    TeacherContinueLearning as TeacherContinueLearning,
    TeacherCourseSummary as TeacherCourseSummary,
    TeacherLearnerDetailProjection as TeacherLearnerDetailProjection,
    TeacherLearnerRow as TeacherLearnerRow,
    TeacherOperationsProjection as TeacherOperationsProjection,
    TeacherProjectionAction as TeacherProjectionAction,
)
from .teacher_presence_assets import (
    PublicSafeTeacherPresenceProjection as PublicSafeTeacherPresenceProjection,
    TeacherPresenceActivationProjection as TeacherPresenceActivationProjection,
    TeacherPresenceAssetActivationRequest as TeacherPresenceAssetActivationRequest,
    TeacherPresenceAssetActivationResponse as TeacherPresenceAssetActivationResponse,
    TeacherPresenceAssetDeletionResponse as TeacherPresenceAssetDeletionResponse,
    TeacherPresenceAssetLibraryProjection as TeacherPresenceAssetLibraryProjection,
    TeacherPresenceAssetOrderRequest as TeacherPresenceAssetOrderRequest,
    TeacherPresenceAssetProjection as TeacherPresenceAssetProjection,
    TeacherPresenceAssetSelectionProjection as TeacherPresenceAssetSelectionProjection,
    TeacherPresenceAssetSelectionResponse as TeacherPresenceAssetSelectionResponse,
    TeacherPresenceAssetUploadIntentRequest as TeacherPresenceAssetUploadIntentRequest,
    TeacherPresenceAssetUploadIntentResponse as TeacherPresenceAssetUploadIntentResponse,
    TeacherPresenceHistoryItem as TeacherPresenceHistoryItem,
    TeacherPresencePreviewProjection as TeacherPresencePreviewProjection,
    TeacherPresenceSystemFallbackProjection as TeacherPresenceSystemFallbackProjection,
)

LessonVideoDisplayOrientation = Literal["landscape", "portrait"]


def _validate_lesson_video_display_orientation(
    *,
    media_type: str,
    display_orientation: str | None,
) -> None:
    normalized_media_type = str(media_type or "").strip().lower()
    if normalized_media_type == "video":
        if display_orientation is None:
            raise ValueError("video media requires display_orientation")
        return
    if display_orientation is not None:
        raise ValueError("display_orientation is valid only for video media")


def _drop_non_video_display_orientation(payload: dict[str, Any]) -> dict[str, Any]:
    if str(payload.get("media_type") or "").strip().lower() != "video":
        payload.pop("display_orientation", None)
    return payload


__all__ = [
    "BookingCalendarAdvisoryLevel",
    "BookingCalendarAdvisoryMetadata",
    "BookingCalendarBlock",
    "BookingCalendarOwnership",
    "BookingCalendarProjection",
    "BookingCalendarViewMode",
    "BookingCalendarVisibilityLevel",
    "CheckoutCreateRequest",
    "CheckoutCreateResponse",
    "CheckoutType",
    "ClassroomAccessAuthoritySource",
    "ClassroomSessionLifecycleEventSummary",
    "ClassroomCTA",
    "ClassroomJoinAction",
    "ClassroomJoinPresenceIndicator",
    "ClassroomAccessDecision",
    "ClassroomAccessResponse",
    "ClassroomAccessRole",
    "ClassroomAuthorizedCourse",
    "ClassroomConversationMessageProjection",
    "ClassroomConversationMessageResponse",
    "ClassroomConversationPostMessageRequest",
    "ClassroomConversationProjection",
    "ClassroomConversationReadStateRequest",
    "ClassroomConversationReadStateResponse",
    "ClassroomConversationReasonRequest",
    "ClassroomConversationSummaryProjection",
    "ClassroomCourseMaterialItem",
    "ClassroomCourseMaterialProjection",
    "ClassroomEntryPlaceholder",
    "ClassroomEntryView",
    "ClassroomIdentityProjection",
    "ClassroomGatheringSummary",
    "ClassroomRecordingProjection",
    "ClassroomTimelyAreaProjection",
    "ClassroomTimelyAreaReasonCode",
    "ClassroomTimelyAreaVisibility",
    "ClassroomTimelyEventKind",
    "ClassroomTimelyEventProjection",
    "ClassroomTimelyEventState",
    "ClassroomRoomOccupancyProjection",
    "ClassroomRoomOccupancyReasonCode",
    "ClassroomRoomOccupancyState",
    "ClassroomWaitingRoomParticipantReadiness",
    "ClassroomWaitingRoomProjection",
    "ClassroomWaitingRoomReadinessItem",
    "ClassroomWaitingRoomReadinessState",
    "ClassroomWaitingRoomState",
    "CourseEntrySummary",
    "CourseEntrySummaryCover",
    "CourseEntrySummaryCTA",
    "CourseEntrySummaryCTAAction",
    "StudioClassroomLiveAction",
    "StudioClassroomLiveLifecycleActionRequest",
    "StudioClassroomLiveLifecycleActionResponse",
    "StudioClassroomRecordingAction",
    "StudioClassroomRecordingControlProjection",
    "StudioClassroomRecordingControlRequest",
    "StudioClassroomRecordingControlResponse",
    "StudioClassroomRecordingStatus",
    "StudioTeacherReplayPreparationProjection",
    "StudioTeacherReplayPreparationResponse",
    "StudioTeacherReplayPreparationState",
    "StudioClassroomNotificationIntentCancelRequest",
    "StudioClassroomNotificationIntentItem",
    "StudioClassroomNotificationIntentProjection",
    "StudioClassroomNotificationIntentRequest",
    "StudioClassroomNotificationIntentResponse",
    "StudioClassroomNotificationIntentState",
    "StudioClassroomNotificationIntentStatus",
    "StudioClassroomNotificationIntentType",
    "ClassroomLiveConversationAuthoringProjection",
    "ClassroomLiveConversationModerationProjection",
    "ClassroomGatheringCountdownProjection",
    "ClassroomLessonEndStateProjection",
    "ClassroomLivePreliveWindowProjection",
    "ClassroomLiveWaitingStateProjection",
    "ClassroomLiveProjection",
    "ClassroomLiveState",
    "ClassroomLiveReasonCode",
    "ClassroomLifecycleState",
    "ClassroomNextGatheringProjection",
    "GatheringRecordingLineageProjectionItem",
    "LearnerClassroomGatheringProjectionItem",
    "SharedGatheringBroadcastProjectionItem",
    "ClassroomLiveJoinFunnelAck",
    "ClassroomLiveJoinFunnelEvent",
    "ClassroomLiveJoinFunnelEventType",
    "ClassroomLiveConversationSocketTicketResponse",
    "ClassroomProviderTokenResponse",
    "ClassroomReplayItem",
    "ClassroomReplayProjection",
    "ClassroomScheduleSummary",
    "ClassroomSessionLifecycleActionState",
    "ClassroomSessionSummary",
    "ClassroomTeacherBoardAvatarProjection",
    "ClassroomTeacherBoardProjection",
    "ClassroomTeacherBoardTeacherProjection",
    "StudioClassroomCreateRequest",
    "StudioClassroomCreateResponse",
    "StudioClassroomGatheringCancelRequest",
    "StudioClassroomGatheringMutationResponse",
    "StudioClassroomGatheringRequest",
    "StudioClassroomResponse",
    "StudioClassroomSessionCreateRequest",
    "StudioClassroomSessionCreateResponse",
    "StudioClassroomSessionLifecycleActionRequest",
    "StudioClassroomSessionLifecycleActionResponse",
    "StudioGatheringAudienceConfirmationRequest",
    "StudioGatheringAudienceCourseFamilyOption",
    "StudioGatheringAudienceDefinitionRequest",
    "StudioGatheringAudienceDifference",
    "StudioGatheringAudienceDifferenceLearner",
    "StudioGatheringAudienceGroupOption",
    "StudioGatheringAudienceGroupSelector",
    "StudioGatheringAudienceOptionsResponse",
    "StudioGatheringAudiencePreviewClassroom",
    "StudioGatheringAudiencePreviewRequest",
    "StudioGatheringAudiencePreviewResponse",
    "StudioGatheringAudienceSelectionRequest",
    "StudioGatheringIdentityRequest",
    "StudioGatheringIdentityResponse",
    "StudioGatheringIdentityMutationResponse",
    "StudioCourseMaterialPublishRequest",
    "StudioCourseMaterialPublishResponse",
    "StudioReplayPublishRequest",
    "StudioReplayPublishResponse",
    "StudioReplayTeacherItem",
    "StudioReplayTeacherProjection",
    "StudioReplayTeacherProjectionResponse",
    "StudioTeacherBoardPublishRequest",
    "StudioTeacherBoardPublishResponse",
    "StudioTeacherBoardRemoveResponse",
    "CreateInvitationRequest",
    "DirectAccessGrantCreatedEnrollment",
    "DirectAccessGrantExistingEnrollment",
    "DirectAccessGrantMembershipResult",
    "DirectAccessGrantRequest",
    "DirectAccessGrantResponse",
    "InvitationActivationRequest",
    "InvitationResponse",
    "MembershipRecord",
    "MembershipResponse",
    "RedeemInvitationRequest",
    "RedeemResponse",
    "ReferralCodeCreateRequest",
    "ReferralCodeCreateResponse",
    "ReferralCodeRecord",
    "ReferralRedeemRequest",
    "ReferralRedeemResponse",
    "SubscriptionCheckoutResponse",
    "SubscriptionInterval",
    "SubscriptionSessionRequest",
    "SourceProvenance",
    "TeacherAttentionItem",
    "TeacherContinueLearning",
    "TeacherCourseSummary",
    "TeacherLearnerDetailProjection",
    "TeacherLearnerRow",
    "TeacherOperationsProjection",
    "PublicSafeTeacherPresenceProjection",
    "TeacherPresenceActivationProjection",
    "TeacherPresenceAssetActivationRequest",
    "TeacherPresenceAssetActivationResponse",
    "TeacherPresenceAssetDeletionResponse",
    "TeacherPresenceAssetLibraryProjection",
    "TeacherPresenceAssetOrderRequest",
    "TeacherPresenceAssetProjection",
    "TeacherPresenceAssetSelectionProjection",
    "TeacherPresenceAssetSelectionResponse",
    "TeacherPresenceAssetUploadIntentRequest",
    "TeacherPresenceAssetUploadIntentResponse",
    "TeacherPresenceHistoryItem",
    "TeacherPresencePreviewProjection",
    "TeacherPresenceSystemFallbackProjection",
    "TeacherProjectionAction",
]


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    refresh_token: str


class TokenPayload(BaseModel):
    sub: UUID


class AuthLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str
    password: str


class AuthRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str
    password: str


class AuthForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str
    invitation_token: str | None = Field(default=None, min_length=1, max_length=512)


class AuthResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str
    new_password: str


class TokenRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recovery_version: str | None = None
    refresh_token: str | None = None

    @model_validator(mode="after")
    def validate_refresh_protocol(self) -> "TokenRefreshRequest":
        if self.recovery_version is None:
            if not isinstance(self.refresh_token, str) or not self.refresh_token:
                raise ValueError("refresh_token is required")
            return self
        if self.recovery_version != "auth_session_recovery.v1":
            raise ValueError("unsupported recovery_version")
        if "refresh_token" not in self.model_fields_set:
            raise ValueError("refresh_token is required for recovery")
        if isinstance(self.refresh_token, str) and not self.refresh_token:
            raise ValueError("refresh_token must be non-empty or null")
        return self


AuthSessionRecoveryOutcome = Literal[
    "session_valid",
    "session_refreshed",
    "reauthentication_required",
    "session_revoked",
    "session_expired_unrecoverable",
    "invalid_recovery_request",
    "provider_temporarily_unavailable",
]


class AuthSessionRecoveryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recovery_version: Literal["auth_session_recovery.v1"] = (
        "auth_session_recovery.v1"
    )
    outcome: AuthSessionRecoveryOutcome
    authentication_state: Literal[
        "authenticated", "reauthentication_required", "anonymous", "unchanged"
    ]
    retry_permitted: bool
    reauthentication_required: bool
    next_action: Literal[
        "none", "read_entry_state", "reauthenticate", "retry_recovery"
    ]
    error_code: str | None
    clear_local_session: bool
    reread_entry_state: bool
    access_token: str | None = None
    token_type: Literal["bearer"] | None = None
    refresh_token: str | None = None

    @model_validator(mode="after")
    def validate_outcome_matrix(self) -> "AuthSessionRecoveryResponse":
        matrix: dict[str, tuple[object, ...]] = {
            "session_valid": (
                "authenticated", False, False, "read_entry_state", None, False, True
            ),
            "session_refreshed": (
                "authenticated", False, False, "read_entry_state", None, False, True
            ),
            "reauthentication_required": (
                "reauthentication_required",
                False,
                True,
                "reauthenticate",
                "unauthenticated",
                True,
                False,
            ),
            "session_revoked": (
                "reauthentication_required",
                False,
                True,
                "reauthenticate",
                "session_revoked",
                True,
                False,
            ),
            "session_expired_unrecoverable": (
                "reauthentication_required",
                False,
                True,
                "reauthenticate",
                "session_expired",
                True,
                False,
            ),
            "invalid_recovery_request": (
                "anonymous",
                False,
                True,
                "reauthenticate",
                "invalid_recovery_request",
                True,
                False,
            ),
            "provider_temporarily_unavailable": (
                "unchanged",
                True,
                False,
                "retry_recovery",
                "auth_provider_temporarily_unavailable",
                False,
                False,
            ),
        }
        actual = (
            self.authentication_state,
            self.retry_permitted,
            self.reauthentication_required,
            self.next_action,
            self.error_code,
            self.clear_local_session,
            self.reread_entry_state,
        )
        if actual != matrix[self.outcome]:
            raise ValueError("recovery outcome fields do not match the v1 matrix")
        tokens = (self.access_token, self.token_type, self.refresh_token)
        if self.outcome == "session_refreshed":
            if not all(isinstance(value, str) and value for value in tokens):
                raise ValueError("session_refreshed requires Aveli token transport")
        elif any(value is not None for value in tokens):
            raise ValueError("token transport is forbidden for this recovery outcome")
        return self

    @model_serializer(mode="plain")
    def serialize_recovery_response(self) -> dict[str, object]:
        result: dict[str, object] = {
            "recovery_version": self.recovery_version,
            "outcome": self.outcome,
            "authentication_state": self.authentication_state,
            "retry_permitted": self.retry_permitted,
            "reauthentication_required": self.reauthentication_required,
            "next_action": self.next_action,
            "error_code": self.error_code,
            "clear_local_session": self.clear_local_session,
            "reread_entry_state": self.reread_entry_state,
        }
        if self.outcome == "session_refreshed":
            result.update(
                access_token=self.access_token,
                token_type=self.token_type,
                refresh_token=self.refresh_token,
            )
        return result


class Profile(BaseModel):
    user_id: UUID
    email: str
    display_name: str | None = None
    bio: str | None = None
    photo_url: str | None = None
    avatar_media_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


class SimpleProfile(BaseModel):
    user_id: UUID
    display_name: Optional[str] = None
    photo_url: Optional[str] = None
    bio: Optional[str] = None


class SessionVisibility(str, Enum):
    draft = "draft"
    published = "published"


class SessionBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    description: Optional[str] = None
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    capacity: Optional[int] = Field(default=None, ge=0)
    price_cents: int = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    visibility: SessionVisibility
    recording_url: Optional[str] = None
    stripe_price_id: Optional[str] = None

    @field_validator("currency")
    @classmethod
    def _validate_currency(cls, value: str) -> str:
        if value.strip() != value or value.lower() != value:
            raise ValueError("currency must be a lowercase 3-letter code")
        return value


class SessionCreateRequest(SessionBase):
    pass


class SessionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = None
    description: Optional[str] = None
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    capacity: Optional[int] = Field(default=None, ge=0)
    price_cents: Optional[int] = Field(default=None, ge=0)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    visibility: Optional[SessionVisibility] = None
    recording_url: Optional[str] = None
    stripe_price_id: Optional[str] = None

    @field_validator("currency")
    @classmethod
    def _validate_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if value.strip() != value or value.lower() != value:
            raise ValueError("currency must be a lowercase 3-letter code")
        return value


class SessionResponse(SessionBase):
    id: UUID
    teacher_id: UUID
    created_at: datetime
    updated_at: datetime


class SessionListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[SessionResponse]


class SessionSlotBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_at: datetime
    end_at: datetime
    seats_total: int = Field(ge=0)


class SessionSlotCreateRequest(SessionSlotBase):
    pass


class SessionSlotUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    seats_total: Optional[int] = Field(default=None, ge=0)
    seats_taken: Optional[int] = Field(default=None, ge=0)


class SessionSlotResponse(SessionSlotBase):
    id: UUID
    session_id: UUID
    seats_taken: int
    created_at: datetime
    updated_at: datetime


class SessionSlotListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[SessionSlotResponse]


class CommunityPost(BaseModel):
    id: UUID
    author_id: UUID
    content: str
    media_paths: List[str] = []
    created_at: datetime
    profile: Optional[SimpleProfile] = None


class CommunityPostCreate(BaseModel):
    content: str
    media_paths: Optional[List[str]] = None


class CommunityPostListResponse(BaseModel):
    items: List[CommunityPost]


class TeacherDirectoryItem(BaseModel):
    user_id: UUID
    headline: Optional[str] = None
    specialties: List[str] = []
    rating: Optional[float] = None
    created_at: datetime
    profile: Optional[SimpleProfile] = None


class TeacherDirectoryResponse(BaseModel):
    items: List[TeacherDirectoryItem]


class SeminarStatus(str, Enum):
    draft = "draft"
    scheduled = "scheduled"
    live = "live"
    ended = "ended"
    canceled = "canceled"


class SeminarSessionStatus(str, Enum):
    scheduled = "scheduled"
    live = "live"
    ended = "ended"
    canceled = "canceled"


class SeminarBase(BaseModel):
    title: str
    description: Optional[str] = None
    scheduled_at: Optional[datetime] = None
    duration_minutes: Optional[int] = Field(default=None, ge=0)


class SeminarCreateRequest(SeminarBase):
    pass


class SeminarUpdateRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    scheduled_at: Optional[datetime] = None
    duration_minutes: Optional[int] = Field(default=None, ge=0)


class SeminarResponse(SeminarBase):
    id: UUID
    host_id: UUID
    host_display_name: Optional[str] = None
    status: SeminarStatus
    livekit_room: Optional[str] = None
    livekit_metadata: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class SeminarListResponse(BaseModel):
    items: List[SeminarResponse]


class SeminarSessionResponse(BaseModel):
    id: UUID
    seminar_id: UUID
    status: SeminarSessionStatus
    scheduled_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    livekit_room: Optional[str] = None
    livekit_sid: Optional[str] = None
    metadata: dict[str, Any] = {}
    created_at: datetime
    updated_at: datetime


class SeminarSessionStartRequest(BaseModel):
    session_id: Optional[UUID] = None
    max_participants: Optional[int] = Field(default=None, ge=0)
    metadata: Optional[dict[str, Any]] = None


class SeminarSessionEndRequest(BaseModel):
    reason: Optional[str] = None


class SeminarSessionStartResponse(BaseModel):
    session: SeminarSessionResponse
    ws_url: str
    token: str


class SeminarRecordingReserveRequest(BaseModel):
    session_id: Optional[UUID] = None
    extension: Optional[str] = "mp4"


class SeminarAttendeeGrantRequest(BaseModel):
    user_id: UUID
    role: str = "participant"
    invite_status: str = "accepted"


class SeminarRegistrationResponse(BaseModel):
    seminar_id: UUID
    user_id: UUID
    role: str
    invite_status: str
    joined_at: Optional[datetime] = None
    left_at: Optional[datetime] = None
    livekit_identity: Optional[str] = None
    livekit_participant_sid: Optional[str] = None
    created_at: datetime
    profile_display_name: Optional[str] = None
    profile_email: Optional[str] = None
    host_course_titles: List[str] = Field(default_factory=list)


class SeminarRecordingResponse(BaseModel):
    id: UUID
    seminar_id: UUID
    session_id: Optional[UUID] = None
    asset_url: str
    status: str
    duration_seconds: Optional[int] = None
    byte_size: Optional[int] = None
    published: bool
    metadata: dict[str, Any] = {}
    created_at: datetime
    updated_at: datetime


class ProfileMediaVisibility(str, Enum):
    draft = "draft"
    published = "published"


class TeacherProfileMediaItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    subject_user_id: UUID
    media_asset_id: UUID
    visibility: ProfileMediaVisibility
    media: Optional["ResolvedMedia"] = None


class TeacherProfileMediaCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    visibility: ProfileMediaVisibility


class TeacherProfileMediaUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: Optional[UUID] = None
    visibility: Optional[ProfileMediaVisibility] = None


class TeacherProfileMediaListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[TeacherProfileMediaItem]


class TeacherProfileMediaPublicResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[TeacherProfileMediaItem]


class HomePlayerUploadItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    teacher_id: UUID
    media_asset_id: UUID
    title: str
    kind: Literal["audio"]
    active: bool
    created_at: datetime
    updated_at: datetime
    media_state: Optional[
        Literal["pending_upload", "uploaded", "processing", "ready", "failed"]
    ] = None


class HomePlayerUploadCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    active: bool = True
    media_asset_id: UUID


class HomePlayerCourseLinkStatus(str, Enum):
    active = "active"
    source_missing = "source_missing"
    course_unpublished = "course_unpublished"


class HomePlayerCourseLinkItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    teacher_id: UUID
    lesson_media_id: Optional[UUID] = None
    title: str
    course_title: str
    enabled: bool
    status: HomePlayerCourseLinkStatus
    kind: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class HomePlayerUploadUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = None
    active: Optional[bool] = None


class HomePlayerCourseLinkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_media_id: UUID
    title: str
    enabled: bool = True


class HomePlayerCourseLinkUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: Optional[bool] = None
    title: Optional[str] = None


class HomePlayerLibraryUploadItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    media_asset_id: UUID
    title: str
    active: bool
    created_at: datetime
    updated_at: datetime
    kind: Literal["audio"]
    media_state: Literal["pending_upload", "uploaded", "processing", "ready", "failed"]


class HomePlayerLibraryCourseLinkItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    lesson_media_id: UUID
    title: str
    course_title: str
    enabled: bool
    created_at: datetime
    updated_at: datetime
    kind: Literal["audio"]
    status: HomePlayerCourseLinkStatus


class HomePlayerLibraryCourseMediaItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    lesson_id: UUID
    lesson_title: Optional[str] = None
    course_id: UUID
    course_title: str
    course_slug: str
    kind: Literal["audio"]
    content_type: Optional[str] = None
    duration_seconds: Optional[int] = None
    position: int
    created_at: Optional[datetime] = None
    media: Optional["ResolvedMedia"] = None


class HomePlayerCatalogTextValue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    surface_id: str
    text_id: str
    authority_class: Literal[
        "contract_text", "backend_status_text", "backend_error_text"
    ]
    canonical_owner: Literal["backend_text_catalog"]
    source_contract: str
    backend_namespace: str
    api_surface: str
    delivery_surface: str
    render_surface: str
    language: Literal["sv"]
    interpolation_keys: List[str] = []
    forbidden_render_fields: List[str] = []
    value: str


class HomePlayerLibraryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uploads: List[HomePlayerLibraryUploadItem]
    course_links: List[HomePlayerLibraryCourseLinkItem]
    course_media: List[HomePlayerLibraryCourseMediaItem]
    text_bundle: Dict[str, HomePlayerCatalogTextValue]


class SeminarDetailResponse(BaseModel):
    seminar: SeminarResponse
    sessions: List[SeminarSessionResponse] = []
    attendees: List[SeminarRegistrationResponse] = []
    recordings: List[SeminarRecordingResponse] = []


class ServiceSummary(BaseModel):
    id: UUID
    title: str
    description: Optional[str] = None
    price_cents: Optional[int] = None
    duration_min: Optional[int] = None
    certified_area: Optional[str] = None
    active: Optional[bool] = None
    created_at: datetime


class MeditationSummary(BaseModel):
    id: UUID
    teacher_id: UUID
    title: str
    description: Optional[str] = None
    audio_path: str
    duration_seconds: Optional[int] = None
    is_public: bool | None = None
    created_at: datetime
    audio_url: Optional[str] = None


class TeacherDetailResponse(BaseModel):
    teacher: Optional[TeacherDirectoryItem] = None
    services: List[ServiceSummary] = []
    meditations: List[MeditationSummary] = []


class ReviewRecord(BaseModel):
    id: UUID
    service_id: UUID
    reviewer_id: UUID
    rating: int
    comment: Optional[str] = None
    created_at: datetime


class ReviewListResponse(BaseModel):
    items: List[ReviewRecord]


class ReviewCreate(BaseModel):
    rating: int
    comment: Optional[str] = None


class MeditationListResponse(BaseModel):
    items: List[MeditationSummary]


class ResolvedMedia(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: UUID
    state: str
    resolved_url: str | None = None


TeacherIdentityBlockType = Literal["text", "image", "video", "audio", "pdf"]


class TeacherIdentityPublicMedia(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_type: TeacherIdentityBlockType
    state: Literal["ready"] = "ready"
    resolved_url: str = Field(min_length=1)


class TeacherIdentityCompactProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    teacher_id: UUID
    display_name: str
    profile_image_url: str | None = None
    featured_image_url: str | None = None
    short_bio: str = ""
    profile_path: str


class TeacherIdentityPublicBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: TeacherIdentityBlockType
    title: str | None = None
    body: str | None = None
    caption: str | None = None
    media: TeacherIdentityPublicMedia | None = None


class TeacherIdentityPublicCourse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    title: str
    description: str | None = None
    cover_url: str | None = None


class TeacherIdentityPublicSpecialOffer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    product_title: str
    product_tagline: str | None = None
    package_description: str
    formatted_price: str | None = None
    image_url: str | None = None


class TeacherIdentityPublicResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    teacher: TeacherIdentityCompactProjection
    blocks: List[TeacherIdentityPublicBlock]
    courses: List[TeacherIdentityPublicCourse]
    special_offers: List[TeacherIdentityPublicSpecialOffer]


class TeacherIdentityEditorBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    position: int = Field(ge=1)
    type: TeacherIdentityBlockType
    title: str | None = None
    body: str | None = None
    caption: str | None = None
    media_asset_id: UUID | None = None
    media_state: str | None = None
    media: TeacherIdentityPublicMedia | None = None


class TeacherIdentityEditorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    teacher_id: UUID
    short_bio: str = ""
    published: bool = False
    blocks: List[TeacherIdentityEditorBlock]


class TeacherIdentityUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    short_bio: str | None = Field(default=None, max_length=1000)
    published: bool | None = None


class TeacherIdentityBlockCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: TeacherIdentityBlockType
    title: str | None = Field(default=None, max_length=200)
    body: str | None = Field(default=None, max_length=8000)
    caption: str | None = Field(default=None, max_length=500)
    media_asset_id: UUID | None = None


class TeacherIdentityBlockUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=200)
    body: str | None = Field(default=None, max_length=8000)
    caption: str | None = Field(default=None, max_length=500)
    media_asset_id: UUID | None = None


class TeacherIdentityBlockReorderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    block_ids: List[UUID] = Field(min_length=1)


class TeacherIdentityMediaUploadUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_type: Literal["image", "video", "audio", "document", "pdf"]
    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(gt=0)


class TeacherIdentityMediaUploadUrlResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    asset_state: Literal["pending_upload"]
    upload_session_id: UUID
    upload_endpoint: str = Field(min_length=1)
    upload_method: Literal["PUT"]
    upload_headers: dict[str, str]
    expires_at: datetime
    completion_endpoint: str = Field(min_length=1)


class ResolvedUrlRenderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolved_url: str = Field(min_length=1)

    @field_validator("resolved_url")
    @classmethod
    def _validate_resolved_url(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("render input resolved_url must be nonblank")
        return normalized


class BrandLogoRenderInput(ResolvedUrlRenderInput):
    pass


class BrandRenderInputs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    logo: BrandLogoRenderInput


class UiBackgroundRenderInput(ResolvedUrlRenderInput):
    pass


class UiBackgroundRenderInputs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default: UiBackgroundRenderInput
    lesson: UiBackgroundRenderInput
    observatory: UiBackgroundRenderInput


class UiRenderInputs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backgrounds: UiBackgroundRenderInputs


class AppRenderInputsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand: BrandRenderInputs
    ui: UiRenderInputs


class CourseCoverMedia(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: UUID
    state: Literal["ready"]
    resolved_url: str = Field(min_length=1)

    @field_validator("resolved_url")
    @classmethod
    def _validate_resolved_url(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("course cover resolved_url must be nonblank")
        return value


class CourseTeacher(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    display_name: str | None = None

    @field_validator("display_name")
    @classmethod
    def _validate_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("course teacher display_name must be nonblank")
        return normalized


class CourseFamilyRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    name: str

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("course family name must be nonblank")
        return normalized


class HomeAudioItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: Literal["course_link", "direct_upload"]
    title: str
    lesson_title: Optional[str] = None
    course_id: Optional[UUID] = None
    course_title: Optional[str] = None
    course_slug: Optional[str] = None
    teacher_id: UUID
    teacher_name: Optional[str] = None
    created_at: datetime
    media: ResolvedMedia


class HomePlayerLogoAsset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_key: Literal["homeplayer_logo_closed", "homeplayer_logo_open"]
    resolved_url: str = Field(min_length=1)

    @field_validator("resolved_url")
    @classmethod
    def _validate_resolved_url(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("homeplayer logo resolved_url must be nonblank")
        return normalized


class HomePlayerLogoSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    closed: HomePlayerLogoAsset
    open: HomePlayerLogoAsset


class HomeAudioFeedResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[HomeAudioItem]
    homeplayer_logo: HomePlayerLogoSet
    text_bundle: Dict[str, HomePlayerCatalogTextValue]


class HomeEntryCoverMedia(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: UUID | None = None
    state: str
    resolved_url: str | None = None


class HomeEntryProgress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["not_started", "in_progress"]
    completed_lesson_count: int = Field(ge=0)
    total_lesson_count: int = Field(ge=0)
    available_lesson_count: int = Field(ge=0)
    percent: float = Field(ge=0.0, le=1.0)
    last_activity_at: datetime | None = None


class HomeEntryNextLesson(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    lesson_title: str
    position: int = Field(ge=1)


class HomeEntryCTAAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["lesson"]
    lesson_id: UUID


_HOME_ENTRY_DEFAULT_START_LABEL = "B\u00f6rja"
_HOME_ENTRY_DEFAULT_UNAVAILABLE_LABEL = "Forts\u00e4tt"


class HomeEntryCTA(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["continue", "unavailable"]
    label: str
    enabled: bool
    action: HomeEntryCTAAction | None = None
    reason_code: str | None = None
    reason_text: str | None = None

    @model_validator(mode="after")
    def _validate_action_contract(self):
        if self.type == "continue":
            if self.enabled is not True:
                raise ValueError("continue CTA must be enabled")
            if self.action is None:
                raise ValueError("continue CTA must include an action")
        if self.type == "unavailable":
            if self.enabled is not False:
                raise ValueError("unavailable CTA must be disabled")
            if self.action is not None:
                raise ValueError("unavailable CTA must not include an action")
        return self


class HomeEntryContinueLearningTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    lesson_id: UUID
    course_title: str | None = None
    lesson_title: str


class HomeEntryContinueLearningResumeState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["lesson_open", "progression_recovery"] = "lesson_open"
    version: Literal["continue_learning_v1"] = "continue_learning_v1"


class HomeEntryContinueLearning(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["available", "none", "recovery_available", "unavailable"]
    target: HomeEntryContinueLearningTarget | None = None
    resume_state: HomeEntryContinueLearningResumeState | None = None
    cta: HomeEntryCTA
    recovery_target: HomeEntryContinueLearningTarget | None = None
    recovery_action: HomeEntryCTA | None = None
    reason_code: str | None = None
    reason_text: str | None = None

    @model_validator(mode="after")
    def _validate_continue_learning_contract(self):
        if self.status == "available":
            if self.target is None:
                raise ValueError("available continue_learning requires target")
            if self.resume_state is None:
                raise ValueError("available continue_learning requires resume_state")
            if self.cta.type != "continue" or not self.cta.enabled:
                raise ValueError("available continue_learning requires enabled CTA")
            if self.cta.action is None:
                raise ValueError("available continue_learning requires CTA action")
            if self.cta.action.lesson_id != self.target.lesson_id:
                raise ValueError("continue_learning CTA must target target.lesson_id")
            if self.recovery_target is not None or self.recovery_action is not None:
                raise ValueError(
                    "available continue_learning must not include recovery"
                )
            return self

        if self.status == "none":
            if self.target is not None:
                if self.cta.type != "continue" or self.cta.action is None:
                    raise ValueError(
                        "none continue_learning may include target only with a "
                        "continue CTA"
                    )
                if self.cta.action.lesson_id != self.target.lesson_id:
                    raise ValueError("continue_learning CTA must target target.lesson_id")
            if self.resume_state is not None:
                raise ValueError("none continue_learning must not include resume_state")
            if self.recovery_target is not None or self.recovery_action is not None:
                raise ValueError("none continue_learning must not include recovery")
            return self

        if self.status == "recovery_available":
            if self.target is None:
                raise ValueError("recovery_available continue_learning requires target")
            if self.resume_state is None:
                raise ValueError(
                    "recovery_available continue_learning requires resume_state"
                )
            if self.resume_state.kind != "progression_recovery":
                raise ValueError(
                    "recovery_available continue_learning requires recovery resume_state"
                )
            if self.cta.type != "unavailable" or self.cta.enabled:
                raise ValueError(
                    "recovery_available continue_learning requires disabled direct CTA"
                )
            if self.cta.action is not None:
                raise ValueError(
                    "recovery_available continue_learning must not include direct action"
                )
            if self.recovery_target is None:
                raise ValueError(
                    "recovery_available continue_learning requires recovery_target"
                )
            if self.recovery_action is None:
                raise ValueError(
                    "recovery_available continue_learning requires recovery_action"
                )
            if (
                self.recovery_action.type != "continue"
                or not self.recovery_action.enabled
            ):
                raise ValueError(
                    "recovery_available continue_learning requires enabled recovery_action"
                )
            if self.recovery_action.action is None:
                raise ValueError(
                    "recovery_available continue_learning requires recovery action target"
                )
            if self.recovery_action.action.lesson_id != self.recovery_target.lesson_id:
                raise ValueError(
                    "continue_learning recovery action must target recovery_target.lesson_id"
                )
            return self

        if self.target is not None:
            raise ValueError("unavailable continue_learning must not include target")
        if self.resume_state is not None:
            raise ValueError(
                "unavailable continue_learning must not include resume_state"
            )
        if self.cta.type != "unavailable" or self.cta.enabled:
            raise ValueError("unavailable continue_learning requires disabled CTA")
        if self.cta.action is not None:
            raise ValueError("unavailable continue_learning must not include action")
        if self.recovery_target is not None or self.recovery_action is not None:
            raise ValueError("unavailable continue_learning must not include recovery")
        return self


def _default_home_entry_continue_learning() -> HomeEntryContinueLearning:
    return HomeEntryContinueLearning(
        status="none",
        target=None,
        resume_state=None,
        cta=HomeEntryCTA(
            type="unavailable",
            label=_HOME_ENTRY_DEFAULT_START_LABEL,
            enabled=False,
            action=None,
            reason_code=None,
            reason_text=None,
        ),
        recovery_target=None,
        recovery_action=None,
        reason_code=None,
        reason_text=None,
    )


class HomeEntryStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eligibility: Literal["ongoing"]
    reason_code: str | None = None


class HomeGatheringProjectionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gathering_id: UUID
    teacher_subject_id: UUID
    teacher_display_name: str | None = Field(default=None, max_length=200)
    audience_definition_id: UUID
    resolution_id: UUID
    title: str = Field(min_length=1, max_length=140)
    description: str | None = Field(default=None, max_length=1200)
    starts_at: datetime
    ends_at: datetime
    lifecycle_status: Literal["scheduled"]
    visibility_status: Literal["visible"]
    audience_type: GatheringAudienceType
    eligible_classroom_count: int = Field(ge=0)
    eligible_learner_count: int = Field(ge=0)
    eligible_classroom_ids: List[UUID] = Field(default_factory=list)
    learner_eligibility_id: UUID
    learner_reason_code: str = Field(pattern=r"^[a-z0-9_.:-]+$", max_length=128)
    learner_source_authority: str = Field(min_length=1, max_length=160)
    learner_source_snapshot: Dict[str, Any] = Field(default_factory=dict)
    eligible_since: datetime
    resolved_at: datetime

    @model_validator(mode="after")
    def _validate_home_gathering_projection(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("Home Gathering projection ends_at must follow starts_at")
        classroom_ids = [str(classroom_id) for classroom_id in self.eligible_classroom_ids]
        if len(classroom_ids) != len(set(classroom_ids)):
            raise ValueError("Home Gathering projection must not duplicate Classrooms")
        if len(classroom_ids) != self.eligible_classroom_count:
            raise ValueError("Home Gathering projection Classroom count mismatch")
        return self


class CelestialGatheringTimelineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gathering_id: UUID
    event_id: str = Field(min_length=1)
    source_authority: Literal["backend_gathering_authority"]
    teacher_display_name: str | None = Field(default=None, max_length=200)
    title: str = Field(min_length=1, max_length=140)
    description: str | None = Field(default=None, max_length=1200)
    occurs_at: datetime
    ends_at: datetime
    state: Literal["past", "current", "upcoming"]
    audience_definition_id: UUID
    resolution_id: UUID
    audience_type: GatheringAudienceType
    eligible_classroom_count: int = Field(ge=0)
    eligible_learner_count: int = Field(ge=0)
    eligible_classroom_ids: List[UUID] = Field(default_factory=list)
    learner_eligibility_id: UUID
    learner_reason_code: str = Field(pattern=r"^[a-z0-9_.:-]+$", max_length=128)
    learner_source_authority: str = Field(min_length=1, max_length=160)

    @model_validator(mode="after")
    def _validate_celestial_gathering_timeline_item(self):
        if self.ends_at <= self.occurs_at:
            raise ValueError("Celestial Gathering Timeline ends_at must follow occurs_at")
        classroom_ids = [
            str(classroom_id) for classroom_id in self.eligible_classroom_ids
        ]
        if len(classroom_ids) != len(set(classroom_ids)):
            raise ValueError("Celestial Gathering Timeline must not duplicate Classrooms")
        if len(classroom_ids) != self.eligible_classroom_count:
            raise ValueError("Celestial Gathering Timeline Classroom count mismatch")
        if self.event_id != f"celestial_gathering:{self.gathering_id}":
            raise ValueError("Celestial Gathering Timeline event_id must derive from Gathering")
        return self


class HomeEntryCelestialEventStyle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: Literal[
        "constellation.purple",
        "constellation.green",
        "constellation.blue",
        "constellation.turquoise_reserved",
    ]
    semantic_color: Literal["purple", "green", "blue", "turquoise_reserved"]


class HomeEntryCelestialCountdown(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["none", "until_occurs", "until_ends"]
    target_at: datetime | None = None
    text_id: str | None = None

    @model_validator(mode="after")
    def _validate_countdown_target(self):
        if self.mode == "none":
            if self.target_at is not None:
                raise ValueError("countdown mode none must not include target_at")
            return self
        if self.target_at is None:
            raise ValueError("countdown target_at is required for active countdowns")
        return self


class HomeEntryCelestialAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal[
        "open_lesson",
        "open_course_entry",
        "open_special_offer",
        "open_intro_selection",
        "open_live_event",
        "open_teacher_event",
        "open_community_event",
        "none",
    ]
    enabled: bool
    label_text_id: str | None = None
    label: str | None = None
    target: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_action_target(self):
        if self.type == "none":
            if self.enabled is not False:
                raise ValueError("action type none must be disabled")
            if self.target:
                raise ValueError("action type none must not include target")
            return self
        if self.enabled and not self.target:
            raise ValueError("enabled celestial action requires a target")
        return self


class HomeEntryCelestialEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1)
    category: (
        Literal[
            "lesson_release",
            "special_offer",
            "live_event",
            "teacher_event",
            "community_event",
        ]
        | None
    ) = None
    kind: Literal[
        "next_lesson_release",
        "intro_explore_recommendation",
        "intro_selection_available",
        "intro_completion_special_offer",
        "lesson_unlock",
        "live_session",
        "meditation",
        "ceremony",
        "teacher_event",
        "community_event",
    ]
    title: str = Field(min_length=1)
    subtitle: str | None = None
    description: str | None = None
    title_text_id: str | None = None
    subtitle_text_id: str | None = None
    description_text_id: str | None = None
    occurs_at: datetime
    ends_at: datetime | None = None
    state: Literal["past", "current", "upcoming"]
    is_next: bool = False
    source_authority: str | None = None
    source_id: str | None = None
    style: HomeEntryCelestialEventStyle | None = None
    countdown: HomeEntryCelestialCountdown | None = None
    action: HomeEntryCelestialAction | None = None
    payload: Dict[str, Any] | None = None
    course_id: UUID | None = None
    lesson_id: UUID | None = None
    course_title: str | None = None
    lesson_title: str | None = None
    unlock_at: datetime | None = None
    display_unlock_at: datetime | None = None
    event_type: str | None = None
    event_title: str | None = None
    event_description: str | None = None

    @model_validator(mode="after")
    def _validate_celestial_event_contract(self):
        if self.ends_at is not None and self.ends_at <= self.occurs_at:
            raise ValueError("celestial event ends_at must be after occurs_at")
        if self.kind == "intro_completion_special_offer":
            required_values: dict[str, object] = {
                "category": self.category,
                "source_authority": self.source_authority,
                "source_id": self.source_id,
                "ends_at": self.ends_at,
                "style": self.style,
                "countdown": self.countdown,
                "action": self.action,
            }
            missing = [
                field_name
                for field_name, value in required_values.items()
                if value is None or value == ""
            ]
            if missing:
                raise ValueError(
                    "intro_completion_special_offer celestial events require "
                    + ", ".join(missing)
                )
            if self.category != "special_offer":
                raise ValueError(
                    "intro_completion_special_offer celestial events require "
                    "category=special_offer"
                )
            if self.source_authority != "intro_transition_milestone":
                raise ValueError(
                    "intro_completion_special_offer celestial events require "
                    "intro-completion source authority"
                )
            if self.style is not None and (
                self.style.token != "constellation.green"
                or self.style.semantic_color != "green"
            ):
                raise ValueError(
                    "special_offer celestial events require green style authority"
                )
            if self.countdown is not None and (
                self.countdown.mode != "until_ends"
                or self.countdown.target_at != self.ends_at
            ):
                raise ValueError(
                    "special_offer celestial events require countdown to ends_at"
                )
            if self.action is not None and self.action.type != "open_special_offer":
                raise ValueError(
                    "special_offer celestial events require open_special_offer action"
                )
            if self.action is not None:
                required_target_keys = {
                    "eligibility_id",
                    "source_authority",
                    "course_group_id",
                    "premium_offer_family_binding_id",
                    "special_offer_id",
                }
                target = self.action.target
                if set(target) != required_target_keys:
                    raise ValueError(
                        "special_offer celestial action target requires "
                        "eligibility_id, source_authority, course_group_id, "
                        "premium_offer_family_binding_id, special_offer_id"
                    )
                if any(
                    not isinstance(target.get(key), str)
                    or not target.get(key, "").strip()
                    for key in required_target_keys
                ):
                    raise ValueError(
                        "special_offer celestial action target authority fields "
                        "must be non-empty strings"
                    )
                if target["eligibility_id"] != self.source_id:
                    raise ValueError(
                        "special_offer celestial action target eligibility_id "
                        "must match source_id"
                    )
                if target["source_authority"] != self.source_authority:
                    raise ValueError(
                        "special_offer celestial action target source_authority "
                        "must match event source_authority"
                    )
            return self
        if self.kind == "intro_selection_available":
            required_values = {
                "category": self.category,
                "source_authority": self.source_authority,
                "source_id": self.source_id,
                "style": self.style,
                "countdown": self.countdown,
                "action": self.action,
            }
            missing = [
                field_name
                for field_name, value in required_values.items()
                if value is None or value == ""
            ]
            if missing:
                raise ValueError(
                    "intro_selection_available celestial events require "
                    + ", ".join(missing)
                )
            if self.category != "lesson_release":
                raise ValueError(
                    "intro_selection_available celestial events require "
                    "category=lesson_release"
                )
            if self.source_authority != "intro_selection_state":
                raise ValueError(
                    "intro_selection_available celestial events require "
                    "Intro Selection source authority"
                )
            if self.style is not None and (
                self.style.token != "constellation.purple"
                or self.style.semantic_color != "purple"
            ):
                raise ValueError(
                    "intro_selection_available celestial events require purple style"
                )
            if self.countdown is not None and self.countdown.mode != "none":
                raise ValueError(
                    "intro_selection_available celestial events require no countdown"
                )
            if self.action is None or self.action.type != "open_intro_selection":
                raise ValueError(
                    "intro_selection_available celestial events require "
                    "open_intro_selection action"
                )
            route = str(self.action.target.get("route") or "").strip()
            if route != "/course-intro-redirect":
                raise ValueError(
                    "intro_selection_available celestial events require "
                    "course intro redirect route"
                )
            return self
        if self.kind == "intro_explore_recommendation":
            named_course = {
                field_name: value
                for field_name, value in (
                    ("course_id", self.course_id),
                    ("course_title", self.course_title),
                    ("subtitle", self.subtitle),
                )
                if value is not None
            }
            if named_course:
                raise ValueError(
                    "intro_explore_recommendation celestial events must not "
                    "name a course (P-03: the learner chooses): "
                    + ", ".join(sorted(named_course))
                )
            required_values = {
                "category": self.category,
                "source_authority": self.source_authority,
                "source_id": self.source_id,
                "style": self.style,
                "countdown": self.countdown,
                "action": self.action,
            }
            missing = [
                field_name
                for field_name, value in required_values.items()
                if value is None or value == ""
            ]
            if missing:
                raise ValueError(
                    "intro_explore_recommendation celestial events require "
                    + ", ".join(missing)
                )
            if self.category != "lesson_release":
                raise ValueError(
                    "intro_explore_recommendation celestial events require "
                    "category=lesson_release"
                )
            if self.source_authority != "intro_selection_state":
                raise ValueError(
                    "intro_explore_recommendation celestial events require "
                    "Intro Selection source authority"
                )
            if self.style is not None and (
                self.style.token != "constellation.purple"
                or self.style.semantic_color != "purple"
            ):
                raise ValueError(
                    "intro_explore_recommendation celestial events require "
                    "purple style"
                )
            if self.countdown is not None and self.countdown.mode != "none":
                raise ValueError(
                    "intro_explore_recommendation celestial events require "
                    "no countdown"
                )
            if self.action is None or self.action.type != "open_intro_selection":
                raise ValueError(
                    "intro_explore_recommendation celestial events require "
                    "open_intro_selection action"
                )
            route = str(self.action.target.get("route") or "").strip()
            if route != "/course-intro-redirect":
                raise ValueError(
                    "intro_explore_recommendation celestial events require "
                    "course intro redirect route"
                )
            return self
        if self.kind == "lesson_unlock":
            required_values = {
                "category": self.category,
                "source_authority": self.source_authority,
                "source_id": self.source_id,
                "style": self.style,
                "countdown": self.countdown,
                "action": self.action,
                "course_id": self.course_id,
                "course_title": self.course_title,
            }
            missing = [
                field_name
                for field_name, value in required_values.items()
                if value is None or value == ""
            ]
            if missing:
                raise ValueError(
                    "lesson_unlock celestial events require " + ", ".join(missing)
                )
            if self.category != "lesson_release":
                raise ValueError(
                    "lesson_unlock celestial events require category=lesson_release"
                )
            if self.style is not None and (
                self.style.token != "constellation.purple"
                or self.style.semantic_color != "purple"
            ):
                raise ValueError("lesson_unlock celestial events require purple style")
            if self.countdown is not None and self.countdown.mode != "none":
                raise ValueError("lesson_unlock celestial events require no countdown")
            if self.state != "current":
                raise ValueError("lesson_unlock celestial events require state=current")
            action = self.action
            assert action is not None
            if action.enabled is not True:
                raise ValueError("lesson_unlock celestial events require an enabled action")
            if not (action.label or "").strip():
                raise ValueError("lesson_unlock celestial events require an action label")
            target = action.target
            if self.source_authority == "intro_next_step":
                if self.lesson_id is None or not (self.lesson_title or "").strip():
                    raise ValueError(
                        "intro_next_step celestial events require lesson_id and "
                        "lesson_title"
                    )
                if action.type != "open_lesson":
                    raise ValueError(
                        "intro_next_step celestial events require open_lesson action"
                    )
                for key in ("lesson_id", "course_id", "course_slug"):
                    if not str(target.get(key) or "").strip():
                        raise ValueError(
                            "intro_next_step celestial action target requires "
                            "lesson_id, course_id, course_slug"
                        )
                if str(target["lesson_id"]) != str(self.lesson_id):
                    raise ValueError(
                        "intro_next_step celestial action target lesson_id must "
                        "match lesson_id"
                    )
                if str(target["course_id"]) != str(self.course_id):
                    raise ValueError(
                        "intro_next_step celestial action target course_id must "
                        "match course_id"
                    )
                return self
            if self.source_authority == "intro_course_entry":
                if self.lesson_id is not None or self.lesson_title is not None:
                    raise ValueError(
                        "intro_course_entry celestial events name a course, not a "
                        "lesson"
                    )
                if action.type != "open_course_entry":
                    raise ValueError(
                        "intro_course_entry celestial events require "
                        "open_course_entry action"
                    )
                for key in ("course_id", "course_slug"):
                    if not str(target.get(key) or "").strip():
                        raise ValueError(
                            "intro_course_entry celestial action target requires "
                            "course_id, course_slug"
                        )
                if str(target["course_id"]) != str(self.course_id):
                    raise ValueError(
                        "intro_course_entry celestial action target course_id must "
                        "match course_id"
                    )
                return self
            raise ValueError(
                "lesson_unlock celestial events require source_authority "
                "intro_next_step or intro_course_entry"
            )
        if self.kind != "next_lesson_release":
            return self
        required_values = {
            "course_id": self.course_id,
            "lesson_id": self.lesson_id,
            "course_title": self.course_title,
            "lesson_title": self.lesson_title,
            "unlock_at": self.unlock_at,
            "display_unlock_at": self.display_unlock_at,
            "event_type": self.event_type,
            "event_title": self.event_title,
            "event_description": self.event_description,
        }
        missing = [
            field_name
            for field_name, value in required_values.items()
            if value is None or value == ""
        ]
        if missing:
            raise ValueError(
                "next_lesson_release celestial events require " + ", ".join(missing)
            )
        if self.event_type != "next_lesson_release":
            raise ValueError(
                "next_lesson_release celestial events require matching event_type"
            )
        if self.unlock_at != self.occurs_at:
            raise ValueError(
                "next_lesson_release celestial events require unlock_at to match occurs_at"
            )
        return self

    @model_serializer(mode="wrap")
    def _serialize_sparse_aligned_fields(self, handler):
        data = handler(self)
        for field_name in (
            "category",
            "description",
            "title_text_id",
            "subtitle_text_id",
            "description_text_id",
            "ends_at",
            "source_authority",
            "source_id",
            "style",
            "countdown",
            "action",
            "payload",
        ):
            if data.get(field_name) is None:
                data.pop(field_name, None)
        return data


class HomeEntryCelestialTimeline(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projection_version: str | None = None
    generated_at: datetime | None = None
    window_start_at: datetime
    window_end_at: datetime
    density_policy_version: str | None = None
    events: List[HomeEntryCelestialEvent]

    @model_validator(mode="after")
    def _validate_window(self):
        if self.window_end_at <= self.window_start_at:
            raise ValueError("celestial timeline window_end_at must be after start")
        return self

    @model_serializer(mode="wrap")
    def _serialize_sparse_aligned_fields(self, handler):
        data = handler(self)
        for field_name in (
            "projection_version",
            "generated_at",
            "density_policy_version",
        ):
            if data.get(field_name) is None:
                data.pop(field_name, None)
        return data


def _default_home_entry_celestial_timeline() -> HomeEntryCelestialTimeline:
    now = datetime.now(timezone.utc)
    return HomeEntryCelestialTimeline(
        window_start_at=now,
        window_end_at=now + timedelta(days=30),
        events=[],
    )


class HomeEntryOngoingCourse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    slug: str
    title: str
    cover_media: HomeEntryCoverMedia
    progress: HomeEntryProgress
    next_lesson: HomeEntryNextLesson
    cta: HomeEntryCTA
    status: HomeEntryStatus

    @model_validator(mode="after")
    def _validate_cta_targets_next_lesson(self):
        action = self.cta.action
        if action is not None and action.lesson_id != self.next_lesson.id:
            raise ValueError("CTA lesson action must target next_lesson.id")
        return self


class HomeEntryClassroomNotificationIndicator(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["none", "available"]
    count: int = Field(default=0, ge=0)
    reason_code: str | None = None

    @model_validator(mode="after")
    def _validate_indicator(self):
        if self.state == "none" and self.count != 0:
            raise ValueError("none notification indicator must have count=0")
        if self.state == "available" and self.count <= 0:
            raise ValueError("available notification indicator requires count")
        return self


class HomeEntryClassroomAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["open_classroom"]
    classroom_id: UUID
    route: str = Field(min_length=1)
    invited_lesson_id: UUID | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def _validate_route_targets_classroom(self):
        expected = f"/classrooms/{self.classroom_id}"
        if self.route != expected:
            raise ValueError("Home Classroom action route must target classroom")
        return self


class HomeEntryJoinPresenceIndicator(BaseModel):
    model_config = ConfigDict(extra="forbid")

    join_presence_id: str = Field(
        pattern=r"^join_presence:[0-9a-f-]{36}$",
        max_length=50,
    )
    gathering_id: UUID
    style: HomeEntryCelestialEventStyle

    @model_validator(mode="after")
    def _validate_canonical_identity(self):
        if self.join_presence_id != f"join_presence:{self.gathering_id}":
            raise ValueError("Join Presence identity must derive from Gathering")
        if (
            self.style.token != "constellation.blue"
            or self.style.semantic_color != "blue"
        ):
            raise ValueError("Join Presence must use canonical blue semantics")
        return self


class HomeEntryClassroom(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classroom_id: UUID
    course_group_id: UUID
    title: str = Field(min_length=1)
    visibility: Literal["visible"]
    order_index: int = Field(ge=0)
    authorized_course_count: int = Field(ge=0)
    notification_indicator: HomeEntryClassroomNotificationIndicator
    join_presence: HomeEntryJoinPresenceIndicator | None = None
    action: HomeEntryClassroomAction


class HomeEntryViewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    continue_learning: HomeEntryContinueLearning = Field(
        default_factory=_default_home_entry_continue_learning
    )
    celestial_timeline: HomeEntryCelestialTimeline = Field(
        default_factory=_default_home_entry_celestial_timeline
    )
    ongoing_courses: List[HomeEntryOngoingCourse]
    classrooms: List[HomeEntryClassroom] = Field(default_factory=list)


class MessageRecord(BaseModel):
    id: UUID
    channel: str
    sender_id: UUID
    content: str
    created_at: datetime


class MessageListResponse(BaseModel):
    items: List[MessageRecord]


class MessageCreate(BaseModel):
    channel: str
    content: str


class TarotRequestRecord(BaseModel):
    id: UUID
    requester_id: UUID
    reader_id: Optional[UUID] = None
    question: str
    status: str
    deliverable_url: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class TarotRequestListResponse(BaseModel):
    items: List[TarotRequestRecord]


class TarotRequestCreate(BaseModel):
    question: str


class TeacherPriorityRecord(BaseModel):
    teacher_id: UUID
    display_name: Optional[str] = None
    email: Optional[str] = None
    photo_url: Optional[str] = None
    priority: int
    notes: Optional[str] = None
    updated_at: Optional[datetime] = None
    updated_by: Optional[UUID] = None
    updated_by_name: Optional[str] = None
    total_courses: int = 0
    published_courses: int = 0


class AdminMetrics(BaseModel):
    total_users: int = 0
    total_teachers: int = 0
    total_courses: int = 0
    published_courses: int = 0
    paid_orders_total: int = 0
    paid_orders_30d: int = 0
    paying_customers_total: int = 0
    paying_customers_30d: int = 0
    revenue_total_cents: int = 0
    revenue_30d_cents: int = 0
    login_events_7d: int = 0
    active_users_7d: int = 0


class AdminSettingsResponse(BaseModel):
    metrics: AdminMetrics
    priorities: List[TeacherPriorityRecord]


E2ETraceEnvironment = Literal["local", "staging", "production"]
E2ETraceStatus = Literal[
    "creating",
    "context_ready",
    "cleanup_in_progress",
    "cleanup_verified",
    "cleanup_retained",
    "cleanup_failed",
    "failed",
]
E2ETraceArtifactType = Literal[
    "operator_authority_grant",
    "operator_authority_revoke",
    "synthetic_user",
    "auth_subject",
    "onboarding_completion",
    "teacher_role_grant",
    "classroom",
    "gathering",
    "enrollment",
    "membership",
    "provider_room",
    "media",
    "file",
    "invitation",
    "payment",
    "notification",
    "billing_audit_log",
    "course_family",
    "course",
    "lesson",
    "lesson_media",
    "media_asset",
    "storage_object",
]
E2ETraceArtifactCleanupStatus = Literal[
    "pending",
    "not_applicable",
    "cleanup_in_progress",
    "deleted",
    "verified_deleted",
    "verified_inactive",
    "retained",
    "blocked",
    "failed",
    "not_found",
]


class E2ETraceCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_owner: str = Field(min_length=1, max_length=200)
    environment: E2ETraceEnvironment = "local"
    trace_key: Optional[str] = Field(
        default=None,
        min_length=4,
        max_length=80,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$",
    )
    synthetic_email: Optional[str] = Field(default=None, max_length=320)

    @field_validator("trace_owner")
    @classmethod
    def _normalize_trace_owner(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("trace_owner must not be blank")
        return normalized

    @field_validator("trace_key")
    @classmethod
    def _normalize_trace_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().lower()
        if not normalized:
            return None
        return normalized

    @field_validator("synthetic_email")
    @classmethod
    def _normalize_synthetic_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().lower()
        if not normalized:
            return None
        if "@" not in normalized:
            raise ValueError("synthetic_email must be an email-like identifier")
        return normalized


class E2ETraceOperatorCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_owner: str = Field(min_length=1, max_length=200)
    environment: E2ETraceEnvironment = "local"
    synthetic_email: Optional[str] = Field(default=None, max_length=320)
    expires_at: Optional[datetime] = None

    @field_validator("trace_owner")
    @classmethod
    def _normalize_trace_owner(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("trace_owner must not be blank")
        return normalized

    @field_validator("synthetic_email")
    @classmethod
    def _normalize_synthetic_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().lower()
        if not normalized:
            return None
        if "@" not in normalized:
            raise ValueError("synthetic_email must be an email-like identifier")
        return normalized


class E2ETraceOperatorAuthorityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    user_id: UUID
    trace_owner: str
    environment: E2ETraceEnvironment
    scope: str
    status: str
    expires_at: datetime
    revoked_at: Optional[datetime] = None
    bound_trace_run_id: Optional[UUID] = None
    granted_by_user_id: UUID
    synthetic_identity: bool
    membership_id: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime


class E2ETraceOperatorCreateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authority: E2ETraceOperatorAuthorityResponse
    synthetic_user_id: UUID
    synthetic_email: str
    synthetic_password_once: str
    onboarding: Dict[str, Any]
    membership: Dict[str, Any]


class E2ETraceOperatorRevokeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authority: E2ETraceOperatorAuthorityResponse
    app_entry_cleanup: Dict[str, Any] = Field(default_factory=dict)


class E2ETraceArtifactResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    trace_run_id: UUID
    artifact_type: E2ETraceArtifactType
    artifact_ref: str
    artifact_uuid: Optional[UUID] = None
    artifact_metadata: Dict[str, Any] = Field(default_factory=dict)
    cleanup_status: E2ETraceArtifactCleanupStatus
    cleanup_order: int
    cleanup_started_at: Optional[datetime] = None
    cleanup_finished_at: Optional[datetime] = None
    verified_at: Optional[datetime] = None
    failure_reason: Optional[str] = None
    retained_reason: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class E2ETraceRunResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    trace_key: str
    trace_owner: str
    environment: E2ETraceEnvironment
    status: E2ETraceStatus
    requested_by_user_id: UUID
    synthetic_user_id: Optional[UUID] = None
    synthetic_email: Optional[str] = None
    learner_synthetic_user_id: Optional[UUID] = None
    learner_synthetic_email: Optional[str] = None
    cleanup_started_at: Optional[datetime] = None
    cleanup_finished_at: Optional[datetime] = None
    verified_at: Optional[datetime] = None
    failure_reason: Optional[str] = None
    retained_reason: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    artifacts: List[E2ETraceArtifactResponse] = Field(default_factory=list)


class E2ETraceCreateResponse(E2ETraceRunResponse):
    synthetic_password_once: str
    learner_synthetic_user_id: UUID
    learner_synthetic_email: str
    learner_synthetic_password_once: str


# ---------------------------------------------------------------------------
# V2 API schemas (Aveli by SoulAveli)
# ---------------------------------------------------------------------------


class MeResponse(BaseModel):
    user_id: UUID
    email: str
    display_name: Optional[str] = None
    role: str


class OrderCreateRequest(BaseModel):
    course_id: Optional[UUID] = None
    bundle_id: Optional[UUID] = None
    amount_cents: Optional[int] = None
    currency: Optional[str] = None
    metadata: Optional[dict[str, Any]] = None


class OrderRecord(BaseModel):
    id: UUID
    user_id: UUID
    course_id: Optional[UUID] = None
    bundle_id: Optional[UUID] = None
    special_offer_id: Optional[UUID] = None
    order_type: str = "one_off"
    amount_cents: int
    currency: str
    status: str
    stripe_checkout_id: Optional[str] = None
    stripe_payment_intent: Optional[str] = None
    stripe_subscription_id: Optional[str] = None
    stripe_customer_id: Optional[str] = None
    metadata: dict[str, Any] = {}
    created_at: datetime
    updated_at: datetime


class OrderResponse(BaseModel):
    order: OrderRecord


class OrderListResponse(BaseModel):
    items: List[OrderRecord]


class CheckoutSessionRequest(BaseModel):
    order_id: UUID
    success_url: str
    cancel_url: str
    customer_email: Optional[str] = None


class CheckoutSessionResponse(BaseModel):
    url: str
    id: str


class SessionCheckoutRequest(BaseModel):
    session_id: Optional[UUID] = None
    session_slot_id: Optional[UUID] = None
    success_url: Optional[str] = None
    cancel_url: Optional[str] = None
    payment_mode: str = Field(default="payment")
    order_type: Optional[str] = None


class SessionCheckoutResponse(BaseModel):
    order_id: UUID
    client_secret: str
    payment_intent_id: Optional[str] = None


class StripeWebhookEvent(BaseModel):
    type: str
    data: dict[str, Any]


class FeedItem(BaseModel):
    id: UUID
    activity_type: str
    actor_id: Optional[UUID] = None
    subject_table: Optional[str] = None
    subject_id: Optional[UUID] = None
    summary: Optional[str] = None
    metadata: dict[str, Any] = {}
    occurred_at: datetime


class FeedResponse(BaseModel):
    items: List[FeedItem]


class LiveKitTokenRequest(BaseModel):
    seminar_id: UUID
    session_id: Optional[UUID] = None


class LiveKitTokenResponse(BaseModel):
    ws_url: str
    token: str


class CertificateStatusUpdate(BaseModel):
    status: str


class NotificationRecord(BaseModel):
    id: UUID
    kind: str
    payload: dict[str, Any]
    is_read: bool
    created_at: datetime


class NotificationListResponse(BaseModel):
    items: List[NotificationRecord]


class NotificationUpdate(BaseModel):
    is_read: bool


class ProfileDetail(BaseModel):
    profile: dict[str, Any]
    is_following: bool
    services: List[dict[str, Any]]
    meditations: List[dict[str, Any]]


class ProfileDetailResponse(ProfileDetail):
    pass


class Course(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    slug: str
    title: str
    teacher: CourseTeacher | None
    family: CourseFamilyRef
    course_group_id: UUID
    group_position: int
    cover_media_id: UUID | None = None
    cover: CourseCoverMedia | None = None
    price_amount_cents: int | None = None
    drip_enabled: bool
    drip_interval_days: Optional[int]
    required_enrollment_source: Literal["purchase", "intro"] | None
    enrollable: bool
    purchasable: bool

    @model_validator(mode="after")
    def _validate_family_matches_course_group(self):
        if self.family.id != self.course_group_id:
            raise ValueError("course family id must match course_group_id")
        return self


class CourseListItem(Course):
    model_config = ConfigDict(extra="forbid")

    description: str


StudioCourseDripMode = Literal[
    "custom_lesson_offsets",
    "legacy_uniform_drip",
    "no_drip_immediate_access",
]
StudioCourseScheduleLockReason = Literal["first_enrollment_exists"]
StudioCourseVisibility = Literal["draft", "private", "public"]


class StudioCourseDripLegacyUniform(BaseModel):
    model_config = ConfigDict(extra="forbid")

    drip_interval_days: int = Field(ge=1)


class StudioCourseDripCustomScheduleRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_id: UUID
    unlock_offset_days: int = Field(ge=0)


class StudioCourseDripCustomSchedule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: List[StudioCourseDripCustomScheduleRow]


class StudioCourseDripAuthoringSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: StudioCourseDripMode
    schedule_locked: bool
    lock_reason: StudioCourseScheduleLockReason | None = None
    legacy_uniform: StudioCourseDripLegacyUniform | None = None


class StudioCourseDripAuthoringDetail(StudioCourseDripAuthoringSummary):
    model_config = ConfigDict(extra="forbid")

    custom_schedule: StudioCourseDripCustomSchedule | None = None
    presentation: Dict[Literal["lesson_created_with_schedule", "first_remaining_lesson"], str]


class StudioCourseSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    slug: str
    title: str
    teacher: CourseTeacher | None
    course_group_id: UUID
    group_position: int
    cover_media_id: UUID | None = None
    cover: CourseCoverMedia | None = None
    price_amount_cents: int | None = None
    visibility: StudioCourseVisibility | None = None
    required_enrollment_source: Literal["purchase", "intro"] | None
    enrollable: bool
    purchasable: bool
    drip_authoring: StudioCourseDripAuthoringSummary


class StudioCourseDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    slug: str
    title: str
    teacher: CourseTeacher | None
    course_group_id: UUID
    group_position: int
    cover_media_id: UUID | None = None
    cover: CourseCoverMedia | None = None
    price_amount_cents: int | None = None
    visibility: StudioCourseVisibility | None = None
    required_enrollment_source: Literal["purchase", "intro"] | None
    enrollable: bool
    purchasable: bool
    drip_authoring: StudioCourseDripAuthoringDetail


class StudioCoursePublishStripe(BaseModel):
    model_config = ConfigDict(extra="forbid")

    required: bool
    product_id: str | None = None
    price_id: str | None = None
    mapping_verified: bool


class StudioCoursePublishDiscovery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    catalog_eligible: bool
    home_entry_eligible: bool


class StudioCoursePublishResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: Literal["course_publish"]
    request_id: str
    operation_id: str
    course_id: UUID
    status: Literal["completed", "not_completed"]
    phase: Literal["published", "not_published"]
    already_published: bool
    db_committed: bool
    visibility: str
    content_ready: bool
    sellable: bool
    stripe: StudioCoursePublishStripe
    discovery: StudioCoursePublishDiscovery


class StudioCourseSetDraftResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: Literal["course_set_draft"]
    request_id: str
    operation_id: str
    course_id: UUID
    phase: Literal["drafted", "already_draft"]
    visibility: Literal["draft"]
    notification_count: int = Field(ge=0)
    idempotent_success: bool


class StudioCourseListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[StudioCourseSummary]


class StudioCourseScheduleLockError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Literal["studio_course_schedule_locked"]
    detail: str
    course_id: UUID
    schedule_locked: Literal[True] = True


class StudioDestructiveDeleteBlockedError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Literal["studio_destructive_delete_blocked"]
    detail: str
    target: Literal["lesson", "course", "exercise"]
    target_id: UUID
    course_id: UUID
    blocked: Literal[True] = True
    reason_code: str


class StudioCorrectionRemoveBlockedError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Literal["studio_correction_remove_blocked"]
    detail: str
    target: Literal["lesson", "exercise"]
    target_id: UUID
    course_id: UUID
    blocked: Literal[True] = True
    reason_code: str


class CourseFamily(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    name: str
    teacher_id: UUID
    created_at: datetime
    course_count: int = Field(ge=0)


class CourseFamilyListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[CourseFamily]


class CoursePricingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_cents: int
    currency: str = Field(min_length=3, max_length=3)

    @field_validator("currency")
    @classmethod
    def _validate_currency(cls, value: str) -> str:
        if value.strip() != value or value.lower() != value:
            raise ValueError("currency must be a lowercase 3-letter code")
        return value


class LandingTeacherCard(BaseModel):
    id: str
    display_name: str
    avatar_url: str | None = None
    featured_image_url: str | None = None
    bio: str | None = None


class LandingTeacherSectionResponse(BaseModel):
    items: List[LandingTeacherCard]


class LessonStructureItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    lesson_title: str
    position: int


class CourseDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course: Course
    lessons: List[LessonStructureItem]
    description: str


class CourseEntryCover(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1)
    alt: str | None = None


class CourseEntryCourse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    slug: str
    title: str
    description: str
    teacher_identity: TeacherIdentityCompactProjection | None = None
    cover: CourseEntryCover | None = None
    required_enrollment_source: Literal["purchase", "intro"] | None = None
    is_premium: bool
    price_amount_cents: int | None = Field(default=None, ge=0)
    price_currency: str | None = Field(default=None, min_length=3, max_length=3)
    formatted_price: str | None = None
    sellable: bool

    @field_validator("price_currency")
    @classmethod
    def _validate_price_currency(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if value.strip() != value or value.lower() != value:
            raise ValueError("price_currency must be a lowercase 3-letter code")
        return value


class CourseAccessLessonReleaseAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["none", "open_lesson"]
    enabled: bool
    target: Dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_action_contract(self):
        if self.type == "none":
            if self.enabled:
                raise ValueError("lesson release action none must be disabled")
            if self.target is not None:
                raise ValueError("lesson release action none must not include target")
            return self
        if not self.enabled:
            raise ValueError("lesson release open_lesson action must be enabled")
        return self


class CourseAccessLessonReleaseProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projection_version: Literal["course_access_lesson_release_v1"] = (
        "course_access_lesson_release_v1"
    )
    source_authority: Literal["course_access"] = "course_access"
    source_id: str = Field(min_length=1)
    course_id: UUID
    enrollment_id: UUID | None
    lesson_id: UUID
    lesson_position: int
    lesson_title: str | None = None
    state: Literal["locked_by_drip", "released", "not_applicable"]
    reason_code: Literal[
        "drip_locked",
        "already_released",
        "not_drip_controlled",
        "access_missing",
        "source_invalid",
    ]
    unlock_at: datetime | None
    display_unlock_at: datetime | None
    message_text_id: str | None
    message_args: Dict[str, Any]
    message: str | None = None
    action: CourseAccessLessonReleaseAction

    @model_validator(mode="after")
    def validate_projection_contract(self):
        if self.display_unlock_at is not None and self.unlock_at is None:
            raise ValueError("display_unlock_at requires unlock_at")
        if self.state == "locked_by_drip":
            if self.reason_code != "drip_locked":
                raise ValueError("locked_by_drip requires drip_locked reason")
            if self.unlock_at is None or self.display_unlock_at is None:
                raise ValueError("locked_by_drip requires unlock timestamps")
            if "display_unlock_at" not in self.message_args:
                raise ValueError(
                    "locked_by_drip requires display_unlock_at message arg"
                )
            if self.action.type != "none" or self.action.enabled:
                raise ValueError("locked_by_drip requires disabled none action")
        if self.state != "released" and self.action.type == "open_lesson":
            raise ValueError("open_lesson action requires released state")
        return self


class CourseEntryLessonAvailability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["unlocked", "locked"]
    can_open: bool
    reason_code: str | None = None
    reason_text: str | None = None
    next_unlock_at: datetime | None = None
    lesson_release: CourseAccessLessonReleaseProjection | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )


class CourseEntryLessonProgression(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["current", "upcoming", "available", "completed"]
    completed_at: datetime | None = None
    is_next_recommended: bool = False
    is_optional: bool = False


class CourseEntryLessonShell(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    lesson_title: str
    position: int
    availability: CourseEntryLessonAvailability
    progression: CourseEntryLessonProgression


class CourseEntryAccess(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_enrolled: bool
    is_in_drip: bool
    is_in_any_intro_drip: bool
    can_enroll: bool
    can_purchase: bool


class CourseEntrySecondaryCTA(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text_id: str
    enabled: bool
    action: dict[str, Any]


class CourseEntryAuthenticationCTA(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: Literal["enroll", "purchase"]
    text_id: str


class CourseEntryCTA(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["enroll", "buy", "continue", "blocked", "unavailable", "ended"]
    label: str
    enabled: bool
    reason_code: str | None = None
    reason_text: str | None = None
    price: dict[str, Any] | None = None
    action: dict[str, Any] | None = None
    secondary: CourseEntrySecondaryCTA | None = None
    authentication: CourseEntryAuthenticationCTA | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class CourseEntryPricing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    price_amount_cents: int | None = Field(default=None, ge=0)
    price_currency: str | None = Field(default=None, min_length=3, max_length=3)
    formatted_price: str | None = None
    sellable: bool

    @field_validator("price_currency")
    @classmethod
    def _validate_price_currency(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if value.strip() != value or value.lower() != value:
            raise ValueError("price_currency must be a lowercase 3-letter code")
        return value


class CourseEntryNextRecommendedLesson(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    lesson_title: str
    position: int


class CourseEntryCourseEnd(BaseModel):

    model_config = ConfigDict(extra="forbid")

    ended_at: datetime
    cause: Literal["opened_final_lesson", "final_unlock_timeout"]
    heading: str
    body: str


class CourseEntryViewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course: CourseEntryCourse
    lessons: List[CourseEntryLessonShell]
    access: CourseEntryAccess
    cta: CourseEntryCTA
    pricing: CourseEntryPricing | None = None
    next_recommended_lesson: CourseEntryNextRecommendedLesson | None = None
    course_end: CourseEntryCourseEnd | None = None
    assessment_rows_available: bool = False


class LessonContentItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    course_id: UUID
    lesson_title: str
    position: int
    content_document: Dict[str, Any]


class LearnerLessonMediaItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    lesson_id: UUID
    media_asset_id: UUID | None = None
    position: int
    media_type: Literal["audio", "image", "video", "document"]
    state: Literal["pending_upload", "uploaded", "processing", "ready", "failed"]
    media: ResolvedMedia | None = None


class LessonViewLesson(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    course_id: UUID
    lesson_title: str
    position: int
    content_document: Optional[Dict[str, Any]] = None


class LessonViewNavigation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    previous_lesson_id: UUID | None = None
    next_lesson_id: UUID | None = None


class LessonViewAccess(BaseModel):
    model_config = ConfigDict(extra="forbid")

    has_access: bool
    is_enrolled: bool
    is_in_drip: bool
    is_premium: bool
    can_enroll: bool
    can_purchase: bool


class LessonViewCTA(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["enroll", "buy", "continue", "blocked", "unavailable"]
    label: str
    enabled: bool
    reason_code: str | None = None
    reason_text: str | None = None
    price: dict[str, Any] | None = None
    action: dict[str, Any] | None = None


class LessonViewPricing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    price_amount_cents: int
    price_currency: str = Field(min_length=3, max_length=3, pattern="^[a-z]{3}$")
    formatted: str


class LessonViewCompletion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    completed: bool
    completed_at: datetime | None

    @model_validator(mode="after")
    def validate_completion_evidence(self):
        if self.completed != (self.completed_at is not None):
            raise ValueError("lesson completion requires matching timestamp evidence")
        return self


class LessonViewProgression(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unlocked: bool
    reason: Literal["available", "drip", "no_access", "completion_order_blocked"]


class LessonViewExerciseProgression(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unlocked: bool
    reason: Literal["available", "parent_locked", "exercise_drip", "no_access"]
    is_optional: bool = False


class LessonViewMedia(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: str
    state: str
    resolved_url: str | None = None


class LessonViewMediaItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_media_id: UUID
    position: int
    media_type: Literal["audio", "image", "video", "document"]
    display_orientation: LessonVideoDisplayOrientation | None = None
    media: LessonViewMedia

    @model_validator(mode="after")
    def validate_display_orientation(self):
        _validate_lesson_video_display_orientation(
            media_type=self.media_type,
            display_orientation=self.display_orientation,
        )
        return self

    @model_serializer(mode="wrap")
    def serialize_lesson_view_media_item(self, serializer):
        return _drop_non_video_display_orientation(serializer(self))


class LessonViewExerciseMediaItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_media_id: UUID
    position: int
    media_type: Literal["audio", "image", "video", "document"]
    media: LessonViewMedia


class LessonViewExercise(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_id: UUID
    lesson_id: UUID
    exercise_title: str
    position: int
    progression: LessonViewExerciseProgression
    content_document: Optional[Dict[str, Any]] = None
    media: List[LessonViewExerciseMediaItem] = Field(default_factory=list)


class LessonViewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson: LessonViewLesson
    navigation: LessonViewNavigation
    access: LessonViewAccess
    cta: LessonViewCTA | None = None
    pricing: LessonViewPricing | None = None
    progression: LessonViewProgression
    completion: LessonViewCompletion | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    media: List[LessonViewMediaItem] = Field(default_factory=list)
    exercises: List[LessonViewExercise] = Field(default_factory=list)
    lesson_release: CourseAccessLessonReleaseProjection | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )

    @model_validator(mode="after")
    def validate_locked_and_unlocked_shapes(self):
        if not self.access.has_access and self.completion is not None:
            raise ValueError("lesson completion requires authorized learner access")
        is_unlocked = self.access.has_access and self.progression.unlocked
        for exercise in self.exercises:
            if exercise.progression.unlocked:
                if exercise.progression.reason != "available":
                    raise ValueError(
                        "unlocked exercise progression.reason must be available"
                    )
                if exercise.content_document is None:
                    raise ValueError(
                        "unlocked exercise requires exercise.content_document"
                    )
            else:
                if exercise.content_document is not None:
                    raise ValueError(
                        "locked exercise must not include exercise.content_document"
                    )
                if exercise.media:
                    raise ValueError("locked exercise must serialize media as []")
                if exercise.progression.reason == "available":
                    raise ValueError(
                        "locked exercise progression.reason must not be available"
                    )

        if is_unlocked:
            if self.lesson.content_document is None:
                raise ValueError(
                    "unlocked lesson_view_surface requires lesson.content_document"
                )
            if self.progression.reason != "available":
                raise ValueError(
                    "unlocked lesson_view_surface progression.reason must be available"
                )
            return self

        if self.lesson.content_document is not None:
            raise ValueError(
                "locked lesson_view_surface must not include lesson.content_document"
            )
        if self.media:
            raise ValueError("locked lesson_view_surface must serialize media as []")
        if any(exercise.progression.unlocked for exercise in self.exercises):
            raise ValueError("locked lesson_view_surface must lock all exercises")
        if self.progression.reason == "available":
            raise ValueError(
                "locked lesson_view_surface progression.reason must be drip or no_access"
            )
        return self


# Deprecated: legacy unlocked-only lesson content response. Use LessonViewResponse
# for canonical lesson_view_surface serialization.
class LessonContentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson: LessonContentItem
    course_id: UUID
    lessons: List[LessonStructureItem]
    media: List[LearnerLessonMediaItem]


class CourseListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[CourseListItem]


DiscoveryFeedSurface = Literal[
    "landing_intro",
    "landing_popular",
    "home",
    "course_catalog",
    "aveli_journey",
]
DiscoverySurface = Literal[
    "landing_intro",
    "landing_popular",
    "home",
    "course_catalog",
    "aveli_journey",
    "package_preview",
    "package_view",
]
DiscoveryItemType = Literal["course", "special_offer"]
DiscoveryCtaType = Literal[
    "view_course",
    "view_package",
    "start_journey",
    "become_member",
    "buy_package",
    "continue_package",
    "unavailable",
]
DiscoveryAccessState = Literal[
    "course_available",
    "package_preview_available",
    "unavailable",
]


class DiscoveryPlacementMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    surface: DiscoverySurface
    position: int = Field(ge=0)
    item_key: str = Field(min_length=1)
    item_type: DiscoveryItemType
    algorithm_version: str = Field(min_length=1)
    density_policy_version: str = Field(min_length=1)
    candidate_set_hash: str = Field(min_length=1)


class DiscoveryCTAProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: DiscoveryCtaType
    text_id: str = Field(min_length=1)
    enabled: bool
    action: dict[str, Any] | None = None
    reason_code: str | None = None


class DiscoveryAccessProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: DiscoveryAccessState
    reason_code: str | None = None


class DiscoveryCourseItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["course"] = "course"
    course: CourseListItem
    cta: DiscoveryCTAProjection
    access: DiscoveryAccessProjection
    placement: DiscoveryPlacementMetadata


class SpecialOfferTeacherSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    teacher_id: UUID
    display_name: str | None = None
    profile_image_url: str | None = None
    short_bio: str | None = None
    profile_path: str | None = None


class SpecialOfferDiscoveryImage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: UUID
    state: Literal["ready"]
    resolved_url: str = Field(min_length=1)
    compositor_version: str | None = None
    output_width: int | None = None
    output_height: int | None = None
    aspect_ratio: float | None = None


class SpecialOfferDiscoveryVideo(BaseModel):
    """Return the current offer video and its resolved playback URL."""

    model_config = ConfigDict(extra="forbid")

    media_id: UUID
    state: Literal["ready"]
    resolved_url: str = Field(min_length=1)


class SpecialOfferIncludedCoursePreview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    slug: str
    title: str
    description: str
    position: int = Field(ge=1)
    group_position: int | None = None
    lesson_count: int = Field(ge=0)
    exercise_count: int = Field(ge=0)
    cover_media_id: UUID | None = None
    cover: CourseCoverMedia | None = None


class SpecialOfferDiscoveryReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lifecycle_status: str
    product_title_ready: bool
    product_description_ready: bool
    product_surface_ready_for_discovery: bool
    image_current: bool
    image_blocked_reason: str | None = None
    prepared: bool
    sellable: bool
    checkout_ready: bool
    checkout_available: bool
    commerce_status: str | None = None
    blocked_reason: str | None = None
    ready_for_discovery: bool


class SpecialOfferValueSummary(BaseModel):
    """Current package comparison for display, independent of the buyer quote."""
    model_config = ConfigDict(extra="forbid")

    package_price_text: str = Field(min_length=1)
    calculation_text: str = Field(min_length=1)
    saving_text: str | None = None
    gift_trio_saving_text: str | None = None
    course_prices_cents: dict[str, int] = Field(default_factory=dict)
    membership_value_cents: int | None = None
    separate_total_cents: int | None = None


class SpecialOfferDiscoveryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["special_offer"] = "special_offer"
    id: UUID
    product_title: str = Field(min_length=1)
    product_tagline: str | None = None
    package_description: str = Field(min_length=1)
    formatted_price: str | None = None
    price_quote: EducationPackageQuoteV3 | SpecialOfferPurchaseQuote | None = None
    education_facts: dict | None = None
    price_comparison_text: str | None = None
    value_summary: SpecialOfferValueSummary | None = None
    teacher: SpecialOfferTeacherSummary | None = None
    image: SpecialOfferDiscoveryImage | None = None
    video: SpecialOfferDiscoveryVideo | None = None
    included_course_count: int = Field(ge=0)
    included_courses: List[SpecialOfferIncludedCoursePreview]
    readiness: SpecialOfferDiscoveryReadiness
    checkout_ready: bool
    checkout_available: bool
    cta: DiscoveryCTAProjection
    access: DiscoveryAccessProjection
    placement: DiscoveryPlacementMetadata


WelcomePageV2ProjectionVersion = Literal["welcome_page_v2_projection_v1"]


class OnboardingWelcomePageTextCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    body: str = Field(min_length=1)


class OnboardingWelcomePageText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    header: str = Field(min_length=1)
    supporting: str = Field(min_length=1)
    membership_value_cards: List[OnboardingWelcomePageTextCard]
    continue_cta: str = Field(min_length=1)


class OnboardingWelcomePageAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal[
        "continue_into_app",
        "open_intro_course",
        "open_special_offer",
        "open_special_offer_acquisition",
    ]
    label: str = Field(min_length=1)
    enabled: bool
    destination_path: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    text_id: str | None = None


class OnboardingWelcomeIntroCourseCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    slug: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    cover_media_id: UUID | None = None
    cover: CourseCoverMedia | None = None
    badge_label: str = Field(min_length=1)
    cta: OnboardingWelcomePageAction


class OnboardingWelcomeIntroCoursesProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["available", "empty", "unavailable"]
    items: List[OnboardingWelcomeIntroCourseCard]


class OnboardingWelcomeSpecialOfferCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    special_offer_id: UUID
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    formatted_price: str | None = None
    image: SpecialOfferDiscoveryImage | None = None
    cta: OnboardingWelcomePageAction


class OnboardingWelcomePageMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projection_version: WelcomePageV2ProjectionVersion


class OnboardingWelcomePageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: WelcomePageV2ProjectionVersion
    text: OnboardingWelcomePageText
    intro_courses: OnboardingWelcomeIntroCoursesProjection
    special_offer: OnboardingWelcomeSpecialOfferCard | None = None
    metadata: OnboardingWelcomePageMetadata


TypedDiscoveryItem = Annotated[
    DiscoveryCourseItem | SpecialOfferDiscoveryItem,
    Field(discriminator="type"),
]


class DiscoveryFeedMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    surface: DiscoveryFeedSurface
    item_count: int = Field(ge=0)
    course_count: int = Field(ge=0)
    special_offer_count: int = Field(ge=0)
    algorithm_version: str = Field(min_length=1)
    density_policy_version: str = Field(min_length=1)
    candidate_set_hash: str = Field(min_length=1)


class DiscoveryFeedResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    surface: DiscoveryFeedSurface
    items: List[TypedDiscoveryItem]
    metadata: DiscoveryFeedMetadata


class SpecialOfferPackagePreviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item: SpecialOfferDiscoveryItem


class SpecialOfferPackageViewMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projection_version: str = Field(min_length=1)
    projection_hash: str = Field(min_length=1)


class SpecialOfferPackageStructureExercise(BaseModel):
    model_config = ConfigDict(extra="forbid")

    position: int = Field(ge=1)
    label: str = Field(min_length=1)


class SpecialOfferPackageStructureLesson(BaseModel):
    model_config = ConfigDict(extra="forbid")

    position: int = Field(ge=1)
    label: str = Field(min_length=1)
    preview_description: str | None = Field(default=None, min_length=1, max_length=2400)
    exercises: List[SpecialOfferPackageStructureExercise]


class SpecialOfferPackageStructureCourse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_position: int = Field(ge=1)
    course_title: str = Field(min_length=1)
    lessons: List[SpecialOfferPackageStructureLesson]


class SpecialOfferPackageViewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item: SpecialOfferDiscoveryItem
    metadata: SpecialOfferPackageViewMetadata
    structure_visibility: Literal["public_generic", "public_named", "member_named"]
    courses: List[SpecialOfferPackageStructureCourse]
    included_lesson_count: int = Field(default=0, ge=0)
    included_exercise_count: int = Field(default=0, ge=0)
    total_duration_seconds: int | None = Field(default=None, ge=0)


class CoursePublicContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    description: str


class CourseEnrollmentRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    user_id: UUID
    course_id: UUID
    source: Literal["purchase", "intro", "invitation", "teacher_manual_grant"]
    granted_at: datetime
    drip_started_at: datetime
    current_unlock_position: int


class CourseAccessStateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    group_position: int
    required_enrollment_source: Literal["purchase", "intro"] | None = None
    is_intro_course: bool
    selection_locked: bool
    enrollable: bool
    purchasable: bool
    can_access: bool
    next_unlock_at: datetime | None = None
    enrollment: CourseEnrollmentRecord | None = None


class IntroSelectionRecoveryAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["open_lesson"]
    enabled: bool
    label: str
    course_id: UUID
    course_slug: str | None = None
    lesson_id: UUID


class IntroSelectionActiveCourse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_slug: str | None = None
    course_title: str | None = None
    # Whose course it is. Since the per-teacher amendment the lock belongs to a
    # teacher, not to the learner as a whole, and a surface that cannot name the
    # teacher cannot say which door closed.
    teacher_id: str | None = None
    selection_available_at: datetime | None = None


class IntroSelectionStateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selection_locked: bool
    selection_lock_reason: (
        Literal[
            "incomplete_drip",
            "inactive_transition_window",
        ]
        | None
    ) = None
    eligible_courses: List[CourseListItem]
    recovery_action: IntroSelectionRecoveryAction | None = None
    active_intro_course: IntroSelectionActiveCourse | None = None
    blocked_teacher_ids: List[str] = []


class LessonCompletionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    user_id: UUID
    course_id: UUID
    lesson_id: UUID
    completed_at: datetime
    completion_source: str


class LearnerCourseFamilyProgressionAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal[
        "open_lesson",
        "open_course_entry",
        "open_intro_selection",
        "none",
    ]
    route: str | None = None
    lesson_id: UUID | None = None
    course_id: UUID | None = None
    course_slug: str | None = None
    course_title: str | None = None
    enabled: bool
    label: str | None = None
    label_text_id: str | None = None


class LearnerCourseFamilyProgressionEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_course_group_id: UUID | None = None
    source_group_position: int | None = None
    successor_group_position: int | None = None
    successor_course_id: UUID | None = None
    access_source: str | None = None
    app_entry_status: str | None = None
    membership_status: str | None = None
    lesson_access_source: str | None = None
    drip_status: str | None = None
    course_renderable: bool | None = None
    lesson_renderable: bool | None = None
    evaluated_at: datetime
    details: Dict[str, Any] = Field(default_factory=dict)


class LearnerCourseFamilyProgressionBlockedReason(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message_text_id: str | None = None
    retry_after: datetime | None = None
    details: Dict[str, Any] = Field(default_factory=dict)


class LearnerCourseFamilyProgressionOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int
    policy_version: str
    source_authority: Literal["learner_course_family_progression"]
    outcome: Literal[
        "allowed",
        "blocked",
        "complete_no_destination",
        "not_applicable",
    ]
    reason_code: Literal[
        "access_source_invalid",
        "already_completed_retry",
        "app_entry_invalid",
        "completion_not_accepted",
        "course_complete_no_successor",
        "membership_invalid",
        "progression_basis_incomplete",
        "source_course_not_in_family",
        "source_lesson_not_final",
        "source_lesson_not_in_source_course",
        "intro_selection_available",
        "intro_selection_locked",
        "intro_selection_no_eligible_courses",
        "successor_allowed",
        "successor_course_access_denied",
        "successor_course_has_no_lessons",
        "successor_course_not_renderable",
        "successor_not_owned",
        "target_lesson_access_missing",
        "target_lesson_drip_blocked",
        "target_lesson_not_renderable",
    ]
    source_course_id: UUID
    source_lesson_id: UUID
    source_completion_id: UUID | None = None
    target_course_id: UUID | None = None
    target_lesson_id: UUID | None = None
    action: LearnerCourseFamilyProgressionAction
    recovery_action: LearnerCourseFamilyProgressionAction | None = None
    evidence: LearnerCourseFamilyProgressionEvidence
    blocked_reason: LearnerCourseFamilyProgressionBlockedReason | None = None


class LessonCompletionCommandResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal[
        "completed",
        "already_completed",
        "lesson_not_found",
        "access_denied",
    ]
    completion: LessonCompletionRecord | None
    course_family_progression: LearnerCourseFamilyProgressionOutcome | None = None


class StudioCoursePublicContentUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str
    special_offer_dependency_confirmation_hash: str | None = None


class StudioCoursePublicContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    description: str


class MediaUploadUrlRequest(BaseModel):
    filename: str
    mime_type: str
    size_bytes: int = Field(ge=1)
    media_type: Literal["audio", "image", "video", "document"]
    course_id: UUID | None = None
    lesson_id: UUID | None = None
    purpose: Literal["lesson_audio", "home_player_audio", "lesson_media"] | None = None


class MediaUploadUrlRefreshRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    media_asset_id: UUID = Field(
        validation_alias=AliasChoices("media_asset_id", "media_id")
    )


class MediaUploadCompleteRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    media_asset_id: UUID = Field(
        validation_alias=AliasChoices("media_asset_id", "media_id")
    )


class MediaAttachRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    media_asset_id: UUID = Field(
        validation_alias=AliasChoices("media_asset_id", "media_id")
    )
    lesson_id: UUID | None = None
    link_scope: Literal["lesson", "home_upload"]
    lesson_media_id: UUID | None = None


class MediaUploadUrlResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    media_asset_id: UUID = Field(
        validation_alias=AliasChoices("media_asset_id", "media_id")
    )
    media_id: UUID | None = None
    upload_url: str
    storage_path: str = Field(
        validation_alias=AliasChoices("storage_path", "object_path")
    )
    object_path: str | None = None
    headers: dict[str, str]
    expires_at: datetime


class MediaStatusResponse(BaseModel):
    media_id: UUID
    state: Literal["pending_upload", "uploaded", "processing", "ready", "failed"]
    error_message: str | None = None
    failure_reason: str | None = None
    failure_timestamp: datetime | None = None
    ingest_format: str | None = None
    streaming_format: str | None = None
    duration_seconds: int | None = None
    codec: str | None = None
    lesson_media_id: UUID | None = None
    lesson_media: dict[str, Any] | None = None


class MediaCompleteResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    media_asset_id: UUID = Field(
        validation_alias=AliasChoices("media_asset_id", "media_id")
    )
    media_id: UUID | None = None
    state: Literal["pending_upload", "uploaded", "processing", "ready", "failed"]
    error_message: str | None = None
    failure_reason: str | None = None
    failure_timestamp: datetime | None = None
    ingest_format: str | None = None
    streaming_format: str | None = None
    duration_seconds: int | None = None
    codec: str | None = None


class MediaAttachResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    media_asset_id: UUID = Field(
        validation_alias=AliasChoices("media_asset_id", "media_id")
    )
    media_id: UUID | None = None
    state: Literal["pending_upload", "uploaded", "processing", "ready", "failed"]
    error_message: str | None = None
    failure_reason: str | None = None
    failure_timestamp: datetime | None = None
    ingest_format: str | None = None
    streaming_format: str | None = None
    duration_seconds: int | None = None
    codec: str | None = None
    lesson_media_id: UUID | None = None
    runtime_media_id: UUID | None = None
    lesson_media: dict[str, Any] | None = None


class MediaPresignRequest(BaseModel):
    intent: Literal["download", "upload"]
    storage_path: str
    filename: str | None = None
    ttl: int | None = None
    content_type: str | None = None
    upsert: bool = False


class MediaPresignResponse(BaseModel):
    url: str
    headers: dict[str, str]
    method: str
    expires_at: datetime
    storage_path: str
    storage_bucket: str | None = None


class LessonMediaPresignRequest(BaseModel):
    filename: str
    content_type: str | None = None
    media_type: Literal["image", "audio", "video", "document", "pdf"] | None = None


class LessonMediaUploadCompleteRequest(BaseModel):
    storage_path: str
    storage_bucket: str
    content_type: str
    byte_size: int
    original_name: str | None = None
    checksum: str | None = None


class MediaPreviewBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[UUID]


class MediaPreviewItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_type: str
    authoritative_editor_ready: bool = False
    resolved_preview_url: str | None = None
    duration_seconds: int | None = None
    file_name: str | None = None
    failure_reason: str | None = None


class MediaPreviewBatchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: dict[str, MediaPreviewItem]


class StudioCourseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    slug: str
    course_group_id: UUID
    cover_media_id: UUID | None = None
    price_amount_cents: int | None = None
    drip_enabled: bool
    drip_interval_days: Optional[int]

    @model_validator(mode="after")
    def _validate_drip_configuration(self):
        if self.drip_enabled and self.drip_interval_days is None:
            raise ValueError("drip_interval_days is required when drip_enabled is true")
        if not self.drip_enabled and self.drip_interval_days is not None:
            raise ValueError(
                "drip_interval_days must be null when drip_enabled is false"
            )
        return self


class StudioCourseFamilyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("name must not be blank")
        return normalized


class StudioCourseFamilyUpdate(StudioCourseFamilyCreate):
    special_offer_dependency_confirmation_hash: str | None = None


class StudioCourseUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    slug: str | None = None
    cover_media_id: UUID | None = None
    price_amount_cents: int | None = None
    special_offer_dependency_confirmation_hash: str | None = None


class StudioCourseDripAuthoringPut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: StudioCourseDripMode
    legacy_uniform: StudioCourseDripLegacyUniform | None = None
    custom_schedule: StudioCourseDripCustomSchedule | None = None

    @model_validator(mode="after")
    def _validate_shape(self):
        if self.mode == "legacy_uniform_drip":
            if self.legacy_uniform is None:
                raise ValueError(
                    "legacy_uniform is required when mode is legacy_uniform_drip"
                )
            if self.custom_schedule is not None:
                raise ValueError(
                    "custom_schedule must be null when mode is legacy_uniform_drip"
                )
            return self

        if self.mode == "custom_lesson_offsets":
            if self.custom_schedule is None:
                raise ValueError(
                    "custom_schedule is required when mode is custom_lesson_offsets"
                )
            if self.legacy_uniform is not None:
                raise ValueError(
                    "legacy_uniform must be null when mode is custom_lesson_offsets"
                )
            return self

        if self.mode == "no_drip_immediate_access":
            if self.legacy_uniform is not None or self.custom_schedule is not None:
                raise ValueError(
                    "legacy_uniform and custom_schedule must be null when mode is no_drip_immediate_access"
                )
            return self

        raise ValueError("Unsupported studio course drip authoring mode")


class StudioCourseFamilyReorder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_position: int = Field(ge=0)


class StudioModuleCreate(BaseModel):
    id: UUID | None = None
    course_id: str
    title: str
    position: int = 0


class StudioModuleUpdate(BaseModel):
    title: str | None = None
    position: int | None = None


class StudioLesson(BaseModel):
    id: UUID
    course_id: UUID
    lesson_title: str
    position: int


class StudioLessonListResponse(BaseModel):
    items: List[StudioLesson]


class StudioLessonStructureCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_title: str
    position: int
    special_offer_dependency_confirmation_hash: str | None = None


class StudioLessonStructureUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_title: str | None = None
    position: int | None = None
    special_offer_dependency_confirmation_hash: str | None = None


class StudioLessonStructure(BaseModel):
    id: UUID
    course_id: UUID
    lesson_title: str
    position: int


class StudioLessonContentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_document: Dict[str, Any]


class StudioLessonContentMediaItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_media_id: UUID
    media_asset_id: UUID | None = None
    position: int
    media_type: Literal["audio", "image", "video", "document"]
    display_orientation: LessonVideoDisplayOrientation | None = None
    state: Literal["pending_upload", "uploaded", "processing", "ready", "failed"]

    @model_validator(mode="after")
    def validate_display_orientation(self):
        _validate_lesson_video_display_orientation(
            media_type=self.media_type,
            display_orientation=self.display_orientation,
        )
        return self

    @model_serializer(mode="wrap")
    def serialize_studio_lesson_content_media_item(self, serializer):
        return _drop_non_video_display_orientation(serializer(self))


class StudioLessonContentRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_id: UUID
    content_document: Dict[str, Any]
    media: List[StudioLessonContentMediaItem] = Field(default_factory=list)


class StudioExerciseMediaItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_media_id: UUID
    exercise_id: UUID
    position: int
    media_type: Literal["audio", "image", "video", "document"]
    state: Literal["pending_upload", "uploaded", "processing", "ready", "failed"]
    media: ResolvedMedia | None = None
    preview_ready: bool = False
    original_name: str | None = None


class StudioExerciseMediaListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[StudioExerciseMediaItem]


class StudioLessonContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_id: UUID
    content_document: Dict[str, Any]


class StudioLessonExercise(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    lesson_id: UUID
    exercise_title: str
    position: int
    unlock_offset_days: int


class StudioLessonExerciseListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[StudioLessonExercise]


class StudioLessonExerciseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_title: str
    position: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Utelämna positionen för att lägga övningen sist i lektionen. "
            "Äldre klienter kan ange en position. Om en pensionerad övning "
            "har den positionen läggs den nya övningen sist."
        ),
    )
    unlock_offset_days: int = Field(default=0, ge=0)


class StudioLessonExerciseStructurePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_title: str | None = None


class StudioLessonExerciseTimingPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unlock_offset_days: int = Field(ge=0)


class StudioLessonExerciseReorderItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    position: int = Field(ge=1)


class StudioLessonExerciseReorderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[StudioLessonExerciseReorderItem]


class StudioCorrectionRemoveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)
    special_offer_dependency_confirmation_hash: str | None = None


class StudioCorrectionRemoveResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    removed: Literal[True] = True
    retired: Literal[True] = True
    target: Literal["lesson", "exercise"]
    target_id: UUID
    course_id: UUID
    lesson_id: UUID | None = None
    exercise_id: UUID | None = None
    audit_id: UUID
    hard_deleted: bool = False
    hard_delete_audit_id: UUID | None = None


class StudioExerciseContentRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_id: UUID
    content_document: Dict[str, Any]
    media: List[StudioExerciseMediaItem] = Field(default_factory=list)


class StudioExerciseContentPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_document: Dict[str, Any]


class StudioExerciseContentWriteResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_id: UUID
    content_document: Dict[str, Any]


class StudioLessonMediaUploadUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    mime_type: str
    size_bytes: int = Field(ge=1)
    media_type: Literal["audio", "image", "video", "document"]


class StudioLessonMediaUploadUrlResponse(BaseModel):
    lesson_media_id: UUID
    lesson_id: UUID
    media_type: Literal["audio", "image", "video", "document"]
    state: Literal["pending_upload"]
    position: int
    upload_url: str
    headers: dict[str, str]
    expires_at: datetime


class StudioLessonMediaCompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StudioLessonMediaItem(BaseModel):
    lesson_media_id: UUID
    lesson_id: UUID
    media_asset_id: UUID | None = None
    position: int
    media_type: Literal["audio", "image", "video", "document"]
    display_orientation: LessonVideoDisplayOrientation | None = None
    state: Literal["pending_upload", "uploaded", "processing", "ready", "failed"]
    media: ResolvedMedia | None = None
    preview_ready: bool
    original_name: str | None = None

    @model_validator(mode="after")
    def validate_display_orientation(self):
        _validate_lesson_video_display_orientation(
            media_type=self.media_type,
            display_orientation=self.display_orientation,
        )
        return self

    @model_serializer(mode="wrap")
    def serialize_studio_lesson_media_item(self, serializer):
        return _drop_non_video_display_orientation(serializer(self))


class StudioLessonMediaListResponse(BaseModel):
    items: List[StudioLessonMediaItem]


class StudioLessonMediaPreviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_media_id: UUID
    lesson_id: UUID
    media_asset_id: UUID
    media_type: Literal["audio", "image", "video", "document"]
    asset_state: Literal["pending_upload", "uploaded", "processing", "ready", "failed"]
    display_orientation: LessonVideoDisplayOrientation | None = None
    resolved_url: str
    preview_url: str
    expires_at: datetime

    @model_validator(mode="after")
    def validate_display_orientation(self):
        _validate_lesson_video_display_orientation(
            media_type=self.media_type,
            display_orientation=self.display_orientation,
        )
        return self

    @model_serializer(mode="wrap")
    def serialize_studio_lesson_media_preview_response(self, serializer):
        return _drop_non_video_display_orientation(serializer(self))


class StudioLessonMediaReorder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_media_ids: List[UUID]


class CanonicalLessonMediaUploadUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_type: Literal["audio", "image", "video", "document"]
    filename: str
    mime_type: str
    size_bytes: int = Field(ge=1)


class CanonicalLessonMediaUploadUrlResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    asset_state: Literal["pending_upload"]
    upload_session_id: UUID
    upload_endpoint: str
    upload_method: Literal["PUT"]
    upload_headers: Dict[str, str]
    expires_at: datetime
    completion_endpoint: str


class CanonicalExerciseMediaUploadUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_type: Literal["audio", "image", "video", "document"]
    filename: str
    mime_type: str
    size_bytes: int = Field(ge=1)


class CanonicalExerciseMediaUploadUrlResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    asset_state: Literal["pending_upload"]
    upload_session_id: UUID
    upload_endpoint: str
    upload_method: Literal["PUT"]
    upload_headers: Dict[str, str]
    expires_at: datetime
    completion_endpoint: str


class CanonicalCourseCoverUploadUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    mime_type: str
    size_bytes: int = Field(ge=1)


class CanonicalCourseCoverUploadUrlResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    asset_state: Literal["pending_upload"]
    upload_session_id: UUID
    upload_endpoint: str
    expires_at: datetime


class CanonicalHomePlayerMediaUploadUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    mime_type: str
    size_bytes: int = Field(ge=1)


class CanonicalHomePlayerMediaUploadUrlResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    asset_state: Literal["pending_upload"]
    upload_session_id: UUID
    upload_endpoint: str
    chunk_upload_url_template: str
    session_status_endpoint: str
    finalize_endpoint: str
    chunk_size: int
    expected_chunks: int
    expires_at: datetime


class CanonicalHomePlayerTusUploadTransport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transport_protocol: Literal["supabase_tus_signed"]
    upload_endpoint: str
    upload_method: Literal["POST"]
    upload_headers: Dict[str, str]
    upload_metadata: Dict[str, str]
    transport_expires_at: datetime

    @model_validator(mode="after")
    def _validate_transport_authority(self):
        endpoint = str(self.upload_endpoint or "").strip()
        if not endpoint.endswith("/storage/v1/upload/resumable/sign"):
            raise ValueError("invalid Supabase TUS upload endpoint")

        if self.transport_expires_at.tzinfo is None:
            raise ValueError("transport_expires_at must be timezone-aware")
        if self.transport_expires_at <= datetime.now(timezone.utc):
            raise ValueError("transport credentials are expired")

        headers = {
            str(key).lower(): str(value) for key, value in self.upload_headers.items()
        }
        if headers.get("tus-resumable") != "1.0.0":
            raise ValueError("TUS transport requires tus-resumable header")
        if not headers.get("x-signature"):
            raise ValueError("TUS transport requires signed upload signature")
        for key, value in headers.items():
            text = f"{key} {value}".lower()
            if key in {"authorization", "apikey", "x-api-key"}:
                raise ValueError("upload transport must not expose API auth headers")
            if "service_role" in text or "service-role" in text or "bearer " in text:
                raise ValueError(
                    "upload transport must not expose service-role secrets"
                )

        metadata = {str(key): str(value) for key, value in self.upload_metadata.items()}
        required_metadata = {"bucketName", "objectName", "contentType"}
        missing = required_metadata - set(metadata)
        if missing:
            raise ValueError("TUS transport metadata is incomplete")
        if not metadata["objectName"].strip().lstrip("/"):
            raise ValueError("TUS transport objectName is required")
        if not metadata["contentType"].strip():
            raise ValueError("TUS transport contentType is required")
        for key, value in metadata.items():
            text = f"{key} {value}".lower()
            if "service_role" in text or "service-role" in text or "secret" in text:
                raise ValueError("upload transport metadata must not expose secrets")
        return self


class CanonicalHomePlayerDirectStorageUploadUrlResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    asset_state: Literal["pending_upload"]
    upload_session_id: UUID
    upload_protocol: Literal["supabase_tus_signed"]
    transport: CanonicalHomePlayerTusUploadTransport
    session_status_endpoint: str
    finalize_endpoint: str
    expires_at: datetime


CanonicalHomePlayerUploadUrlResponse = (
    CanonicalHomePlayerMediaUploadUrlResponse
    | CanonicalHomePlayerDirectStorageUploadUrlResponse
)


class CanonicalMediaUploadSessionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_bytes: int = Field(ge=1)
    content_type: str


class CanonicalMediaUploadSessionChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_index: int
    byte_start: int
    byte_end: int
    size_bytes: int
    sha256: str


class CanonicalMediaUploadSessionStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    upload_session_id: UUID
    media_asset_id: UUID
    owner_user_id: UUID
    state: Literal["open", "finalized", "expired"]
    asset_state: Literal["pending_upload", "uploaded", "processing", "ready", "failed"]
    total_bytes: int
    content_type: str
    chunk_size: int
    expected_chunks: int
    received_bytes: int
    expires_at: datetime
    chunks: List[CanonicalMediaUploadSessionChunk]


class CanonicalMediaUploadChunkResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    upload_session_id: UUID
    media_asset_id: UUID
    chunk_index: int
    byte_start: int
    byte_end: int
    size_bytes: int
    sha256: str
    received_bytes: int


class CanonicalMediaUploadFinalizeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    upload_session_id: UUID
    media_asset_id: UUID
    asset_state: Literal["uploaded", "processing", "ready", "failed"]


class CanonicalProfileAvatarInitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    mime_type: str
    size_bytes: int = Field(ge=1)


class CanonicalProfileAvatarInitResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    asset_state: Literal["pending_upload"]
    upload_session_id: UUID
    upload_endpoint: str
    expires_at: datetime


class CanonicalProfileAvatarAttachRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID


class CanonicalMediaAssetUploadBytesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    uploaded: Literal[True]


class CanonicalMediaAssetUploadCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CanonicalMediaAssetUploadCompletionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    asset_state: Literal["uploaded"]


class CanonicalMediaAssetStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    asset_state: Literal["pending_upload", "uploaded", "processing", "ready", "failed"]
    failure_reason: str | None = None
    failure_timestamp: datetime | None = None


class CanonicalMediaPipelineLastEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_type: Literal[
        "upload_completed",
        "processing_started",
        "attempt_started",
        "source_materialized",
        "transcode_started",
        "transcode_completed",
        "derived_upload_completed",
        "ready",
        "deferred",
        "retry_scheduled",
        "failed",
    ]
    occurred_at: datetime | None = None


class CanonicalMediaPipelineFailure(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str
    timestamp: datetime | None = None


class CanonicalMediaPipelineObservability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ledger_present: bool
    source: Literal["durable_event_ledger", "asset_state_only"]


class CanonicalMediaPipelineStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    asset_state: Literal["pending_upload", "uploaded", "processing", "ready", "failed"]
    pipeline_stage: Literal[
        "uploaded",
        "processing",
        "attempting",
        "source_materialized",
        "transcoding",
        "transcoded",
        "derived_uploaded",
        "ready",
        "deferred",
        "retry_scheduled",
        "failed",
        "observability_gap",
    ]
    attempts: int
    next_retry_at: datetime | None = None
    last_event: CanonicalMediaPipelineLastEvent | None = None
    failure: CanonicalMediaPipelineFailure | None = None
    observability: CanonicalMediaPipelineObservability


class CanonicalLessonMediaPlacementCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    display_orientation: LessonVideoDisplayOrientation | None = None


class CanonicalLessonMediaPlacementPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_orientation: LessonVideoDisplayOrientation


class CanonicalExerciseMediaPlacementCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID


class CanonicalLessonMediaPlacementResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_media_id: UUID
    lesson_id: UUID
    media_asset_id: UUID
    position: int
    media_type: Literal["audio", "image", "video", "document"]
    display_orientation: LessonVideoDisplayOrientation | None = None
    asset_state: Literal["uploaded", "processing", "ready"]

    @model_validator(mode="after")
    def validate_display_orientation(self):
        _validate_lesson_video_display_orientation(
            media_type=self.media_type,
            display_orientation=self.display_orientation,
        )
        return self

    @model_serializer(mode="wrap")
    def serialize_lesson_media_placement_response(self, serializer):
        return _drop_non_video_display_orientation(serializer(self))


class CanonicalLessonMediaPlacementPatchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_media_id: UUID
    lesson_id: UUID
    media_asset_id: UUID
    position: int
    media_type: Literal["video"]
    display_orientation: LessonVideoDisplayOrientation
    asset_state: Literal["uploaded", "processing", "ready", "failed"]


class CanonicalExerciseMediaPlacementResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_media_id: UUID
    exercise_id: UUID
    position: int
    media_type: Literal["audio", "image", "video", "document"]
    asset_state: Literal["uploaded", "processing", "ready"]


class CanonicalMediaPlacementReadResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_media_id: UUID
    lesson_id: UUID
    media_asset_id: UUID
    position: int
    media_type: Literal["audio", "image", "video", "document"]
    display_orientation: LessonVideoDisplayOrientation | None = None
    asset_state: Literal["uploaded", "processing", "ready", "failed"]
    media: ResolvedMedia | None

    @model_validator(mode="after")
    def validate_display_orientation(self):
        _validate_lesson_video_display_orientation(
            media_type=self.media_type,
            display_orientation=self.display_orientation,
        )
        return self

    @model_serializer(mode="wrap")
    def serialize_media_placement_read_response(self, serializer):
        return _drop_non_video_display_orientation(serializer(self))


class CanonicalExerciseMediaPlacementReadResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_media_id: UUID
    exercise_id: UUID
    position: int
    media_type: Literal["audio", "image", "video", "document"]
    asset_state: Literal["uploaded", "processing", "ready", "failed"]
    media: ResolvedMedia | None


class StudioExerciseMediaReorderItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_media_id: UUID
    position: int = Field(ge=1)


class StudioExerciseMediaReorderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[StudioExerciseMediaReorderItem]


class CanonicalLessonMediaDeleteAllResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deleted: Literal[True]
    lesson_media_id: UUID
    lesson_id: UUID
    media_asset_id: UUID
    storage_targets_deleted: int
    storage_targets_remaining: int


class MediaReorder(BaseModel):
    media_ids: List[str]


class LessonReorderItem(BaseModel):
    id: str
    position: int


class LessonReorder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lessons: List[LessonReorderItem]
    special_offer_dependency_confirmation_hash: str | None = None


class SubscriptionPlan(BaseModel):
    id: UUID
    name: str
    price_cents: int
    interval: str
    is_active: bool


class SubscriptionPlanListResponse(BaseModel):
    items: List[SubscriptionPlan]


class SubscriptionStatusResponse(BaseModel):
    has_active: bool
    subscription: Optional[dict[str, Any]] = None


class CouponPreviewRequest(BaseModel):
    plan_id: UUID
    code: Optional[str] = None


class CouponPreviewResponse(BaseModel):
    valid: bool
    pay_amount_cents: int


class CouponRedeemRequest(BaseModel):
    plan_id: UUID
    code: str


class CouponRedeemResponse(BaseModel):
    ok: bool
    reason: Optional[str] = None
    subscription: Optional[dict[str, Any]] = None


class OrderCourseCreateRequest(BaseModel):
    course_id: UUID
    amount_cents: int
    currency: Optional[str] = "sek"
    metadata: Optional[dict[str, Any]] = None


class CreateCheckoutSessionRequest(BaseModel):
    order_id: UUID
    success_url: str
    cancel_url: str
    customer_email: Optional[str] = None


class CreateSubscriptionRequest(BaseModel):
    user_id: UUID
    price_id: str


class CreateSubscriptionResponse(BaseModel):
    subscription_id: str
    client_secret: Optional[str] = None
    status: Optional[str] = None


class CancelSubscriptionRequest(BaseModel):
    subscription_id: str


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: Optional[str] = None
    bio: Optional[str] = None


class CredentialVisibilityDecision(BaseModel):
    """`POST /credentials/visibility` (ACS01 §4): the holder's choice and the consent text version."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["shown", "hidden"]
    consent_text_version: int


class DiplomaRestartTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revoked_credential_id: UUID


class AssessmentAttemptStartRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    command_id: UUID | None = None
    conduct_text_version: int | None = Field(default=None, strict=True)
    restart_target: DiplomaRestartTarget | None = None


class AssessmentAttemptCancelRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    command_id: UUID


class QualificationRecoveryRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    command_id: UUID


class AssessmentAttemptSubmitRequest(BaseModel):
    """`POST /assessments/attempts/{attempt_id}/submit`: the chosen option indexes per served question."""

    model_config = ConfigDict(extra="forbid")

    # Keep raw JSON: the domain returns answers_invalid (409), without coercion.
    answers: Any


class StudioAssessmentPut(BaseModel):
    """`PUT /studio/assessments/{assessment_id}` (ACS01 §2): placement at creation, then
    title, draw size (ASMT01 §7) and status."""

    model_config = ConfigDict(extra="forbid")

    scope: Literal["lesson", "course", "family"]
    course_family_id: UUID | None = None
    course_id: UUID | None = None
    lesson_id: UUID | None = None
    title: str
    served_question_count: int
    status: Literal["draft", "retired"] | None = None


class StudioAssessmentStepPost(BaseModel):
    """`POST /studio/courses/{course_id}/assessment-step` (ACS01 §2 as amended by ACA02 §5.9):
    the client's id for the course sub-test, so a repeat with the same id is idempotent; the
    server draws one when the body is absent."""

    model_config = ConfigDict(extra="forbid")

    assessment_id: UUID | None = None


class StudioDraftQuestionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID | None = None
    creation_id: UUID | None = None
    position: int
    kind: Literal["single", "multi", "boolean"]
    prompt: str
    options: list[Any]
    explanation: str
    source_block_ref: dict[str, Any] = Field(default_factory=dict)
    correct: list[int]
    source: dict[str, Any] | None = None

    @model_validator(mode="before")
    @classmethod
    def validate_question_pair(cls, value: Any) -> Any:
        from ..services.assessment_question_validation import validate_question

        if isinstance(value, dict):
            if value.get("id") is not None and value.get("creation_id") is not None:
                raise ValueError("id and creation_id are mutually exclusive")
            value = {"source_block_ref": {}, **value}
            # Placement is resolved under repository locks. Boolean is checked
            # here as a subtest; the family writer subsequently refuses it.
            validate_question(
                scope="course" if value.get("kind") == "boolean" else "family",
                bank_authority="teacher", question=value, correct=value.get("correct"),
            )
        return value


class StudioDraftQuestionsPut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questions: list[StudioDraftQuestionItem]
    expected_version_id: UUID | None = None


class StudioQuestionEdit(BaseModel):
    """`PUT .../draft/questions/{question_id}`: the teacher's edit (ASMT01 Law 15); it drops the approval."""

    model_config = ConfigDict(extra="forbid")

    position: int | None = None
    expected_revision: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    kind: Literal["single", "multi", "boolean"]
    prompt: str
    options: list[Any]
    explanation: str
    source_block_ref: dict[str, Any] = Field(default_factory=dict)
    correct: list[int]
    source: dict[str, Any] | None = None

    @model_validator(mode="before")
    @classmethod
    def validate_question_pair(cls, value: Any) -> Any:
        from ..services.assessment_question_validation import validate_question

        if isinstance(value, dict):
            value = {"source_block_ref": {}, **value}
            # Placement is resolved under repository locks. Boolean is checked
            # here as a subtest; the family writer subsequently refuses it.
            validate_question(
                scope="course" if value.get("kind") == "boolean" else "family",
                bank_authority="teacher", question=value, correct=value.get("correct"),
            )
        return value


class StudioCredentialDefinitionPut(BaseModel):
    """`PUT /studio/course-families/{family_id}/credential-definition` (ACS01 §2, CRED01 Law 2)."""

    model_config = ConfigDict(extra="forbid")

    title: str
    # Accepted only for compatibility with deployed clients; never an authority.
    examiner_signature_name: str | None = None
    quality_assurance_confirmed: bool


class OperatorAveliQuestionItem(BaseModel):
    """One of Aveli's quality-assurance questions, written by the operator by hand (ASMT01 Law 18)."""

    model_config = ConfigDict(extra="forbid")

    id: UUID | None = None
    position: int
    kind: Literal["single", "multi"]
    prompt: str
    options: list[Any]
    explanation: str
    correct: list[int]

    @model_validator(mode="before")
    @classmethod
    def validate_question_pair(cls, value: Any) -> Any:
        from ..services.assessment_question_validation import validate_question

        if isinstance(value, dict):
            validate_question(scope="family", bank_authority="aveli",
                              question=value, correct=value.get("correct"))
        return value


class OperatorAveliQuestionsPut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questions: list[OperatorAveliQuestionItem]


class OnboardingCreateProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str
    bio: Optional[str] = None
    profile_notice_text_version: Optional[str] = None

    @field_validator("display_name")
    @classmethod
    def validate_display_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("display_name_required")
        return normalized

    @field_validator("bio")
    @classmethod
    def normalize_bio(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()


class PurchaseClaimRequest(BaseModel):
    token: UUID


class PurchaseClaimResponse(BaseModel):
    ok: bool


class OnboardingStateResponse(BaseModel):
    onboarding_state: str


class OnboardingCompletionResponse(BaseModel):
    status: Literal["completed"]
    onboarding_state: Literal["completed"]
    token_refresh_required: Literal[True]


class MembershipTierElectionRequest(BaseModel):
    elected_tier: Literal["free", "paid"]


class EntryStateResponse(BaseModel):
    can_enter_app: bool
    onboarding_state: str
    onboarding_completed: bool
    membership_active: bool
    needs_onboarding: bool
    needs_payment: bool
    needs_tier_election: bool = False
    pending_invitation_count: int = Field(default=0, ge=0)
    has_live_lesson_invitation: bool = Field(
        default=False, exclude_if=lambda value: not value
    )
    role: str
    membership: Optional[Dict[str, Any]] = None
    onboarding_ui: Optional[Dict[str, str]] = None
    # DPP-C4-PRO-ENTRY-STATE-AMENDMENT-v1: the single typed tier read (M-06).
    # None = no active membership; "unavailable" = the tier read failed while the
    # row's own facts could be read. Grants nothing and routes nothing.
    membership_tier: Optional[Literal["free_member", "member", "pro", "unavailable"]] = None


class EntitlementsMembership(BaseModel):
    is_active: bool
    status: Optional[str] = None


class EntitlementsResponse(BaseModel):
    membership: Optional[EntitlementsMembership] = None
    courses: List[str]
