import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/observability/aveli_observability.dart';

const teacherCourseFamilyOperationalIndexFeatureId =
    'teacher_course_family_operational_index';
const teacherCourseFamilyOperationalIndexPresentationId =
    'teacher_studio_course_family_operational_index';
const teacherCourseFamilyOperationalIndexComponentId =
    'teacher_classroom_entry_section';

const _safeEvidenceFields = <String>{
  'feature_id',
  'feature_attempt_id',
  'presentation_id',
  'component_id',
  'boundary_id',
  'stage',
  'result',
  'request_generation',
  'backend_request_id',
  'status_code',
  'status_class',
  'backend_duration_ms',
  'client_elapsed_ms',
  'payload_size_bytes',
  'transfer_size_bytes',
  'received_item_count',
  'view_model_item_count',
  'rendered_item_count',
  'state_a_count',
  'state_b_count',
  'state_c_count',
  'open_action_count',
  'activate_action_count',
  'no_action_count',
  'enabled_action_count',
  'disabled_action_count',
  'action_type',
  'presentation_state',
  'refresh_cause',
  'lifetime_transition_id',
  'predecessor_state',
  'successor_state',
  'failure_class',
  'earliest_failure_boundary',
  'timeout',
  'cancelled',
};

final class TeacherCourseFamilyOperationalIndexObservabilityContext {
  TeacherCourseFamilyOperationalIndexObservabilityContext()
    : featureAttemptId = AveliObservability.newCorrelationId();

  final String featureAttemptId;
  final Set<String> _emittedOnce = <String>{};
  String? _requestId;
  String? _backendRequestId;
  String? _earliestFailureBoundary;
  var _requestGeneration = 0;
  var _featureMounted = false;
  var _lifetimeTransitionSequence = 0;

  int get requestGeneration => _requestGeneration;
  String? get requestId => _backendRequestId ?? _requestId;
  String? get earliestFailureBoundary => _earliestFailureBoundary;
  bool get featureMounted => _featureMounted;

  void featureMountStarted() {
    _featureMounted = true;
    emitBoundary(
      eventName: 'tcrm.feature_mount_started',
      boundaryId: 'feature_mount',
      stage: 'feature_mount',
      owner: 'teacher_classroom_entry_section',
      result: 'started',
      outcome: 'start',
      onceKey: 'feature_mount_started',
    );
  }

  void featureMountCompleted() {
    emitBoundary(
      eventName: 'tcrm.feature_mount_completed',
      boundaryId: 'feature_mount',
      stage: 'feature_mount',
      owner: 'teacher_classroom_entry_section',
      result: 'mounted',
      outcome: 'complete',
      onceKey: 'feature_mount_completed',
    );
  }

  void featureDisposed() {
    if (!_featureMounted) return;
    emitBoundary(
      eventName: 'tcrm.feature_disposal_started',
      boundaryId: 'feature_disposal',
      stage: 'feature_disposal',
      owner: 'teacher_classroom_entry_section',
      result: 'started',
      outcome: 'start',
      onceKey: 'feature_disposal_started',
    );
    emitBoundary(
      eventName: 'tcrm.feature_disposal_completed',
      boundaryId: 'feature_disposal',
      stage: 'feature_disposal',
      owner: 'teacher_classroom_entry_section',
      result: 'disposed',
      outcome: 'complete',
      onceKey: 'feature_disposal_completed',
    );
    _featureMounted = false;
  }

  int beginRequest() {
    _requestGeneration += 1;
    _requestId = null;
    _backendRequestId = null;
    _earliestFailureBoundary = null;
    return _requestGeneration;
  }

  void bindRequestId(String requestId) {
    _requestId = requestId;
  }

  void bindBackendRequestId(String? requestId) {
    final normalized = requestId?.trim();
    if (normalized != null && normalized.isNotEmpty) {
      _backendRequestId = normalized;
    }
  }

  void recordFailure(String boundaryId) {
    _earliestFailureBoundary ??= boundaryId;
  }

  void observeRefresh(String cause) {
    if (!_featureMounted) return;
    _lifetimeTransitionSequence += 1;
    emitBoundary(
      eventName: 'tcrm.feature_refresh_initiated',
      boundaryId: 'feature_lifetime',
      stage: 'feature_lifetime',
      owner: 'teacher_course_family_operational_index_freshness',
      result: 'refresh_requested',
      outcome: 'start',
      data: <String, Object?>{
        'refresh_cause': cause,
        'lifetime_transition_id': 'refresh_$_lifetimeTransitionSequence',
        'predecessor_state': 'presented_or_waiting',
        'successor_state': 'refresh_requested',
      },
    );
  }

  void emitBoundary({
    required String eventName,
    required String boundaryId,
    required String stage,
    required String owner,
    required String result,
    required String outcome,
    Map<String, Object?> data = const <String, Object?>{},
    String? onceKey,
    String severity = ObservabilitySeverity.info,
    int level = 800,
  }) {
    if (onceKey != null && !_emittedOnce.add(onceKey)) return;
    final safeData = <String, Object?>{
      'feature_id': teacherCourseFamilyOperationalIndexFeatureId,
      'feature_attempt_id': featureAttemptId,
      'presentation_id': teacherCourseFamilyOperationalIndexPresentationId,
      'component_id': teacherCourseFamilyOperationalIndexComponentId,
      'boundary_id': boundaryId,
      'stage': stage,
      'result': result,
      'request_generation': _requestGeneration,
      if (_backendRequestId != null) 'backend_request_id': _backendRequestId,
      for (final entry in data.entries)
        if (_safeEvidenceFields.contains(entry.key)) entry.key: entry.value,
    };
    try {
      AveliObservability.emit(
        eventName: eventName,
        category: ObservabilityCategory.api,
        phase: 'teacher_course_family_operational_index',
        owner: owner,
        outcome: outcome,
        severity: severity,
        level: level,
        trace: AveliObservability.traceContext(
          requestId: requestId,
          correlationId: featureAttemptId,
        ),
        consolePrefix: '[TCRM]',
        data: safeData,
      );
    } catch (_) {
    }
  }
}

final teacherCourseFamilyOperationalIndexObservabilityContextProvider =
    Provider.autoDispose<
      TeacherCourseFamilyOperationalIndexObservabilityContext
    >((ref) {
      return TeacherCourseFamilyOperationalIndexObservabilityContext();
    });
