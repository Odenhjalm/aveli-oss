import 'package:flutter/foundation.dart';

import 'package:aveli/editor/document/lesson_document.dart';
import 'package:aveli/features/offers/data/education_offer_facts.dart';
import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
export 'package:aveli/features/courses/data/lesson_view_surface.dart';
import 'package:aveli/shared/utils/course_cover_contract.dart';
import 'package:aveli/shared/utils/lesson_video_display_orientation.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';

Object? _requireResponseField(Object? payload, String key, String label) {
  switch (payload) {
    case final Map data when data.containsKey(key):
      return data[key];
    case final Map _:
      throw StateError('$label is missing required field: $key');
    default:
      throw StateError('$label returned a non-object payload');
  }
}

String _requiredResponseString(Object? payload, String key, String label) {
  final value = _requireResponseField(payload, key, label);
  if (value is String && value.isNotEmpty) {
    return value;
  }
  throw StateError('$label field "$key" must be a non-empty string');
}

String _requiredResponseText(Object? payload, String key, String label) {
  final value = _requireResponseField(payload, key, label);
  if (value is String) {
    return value;
  }
  throw StateError('$label field "$key" must be a string');
}

String? _nullableResponseString(Object? payload, String key, String label) {
  final value = _requireResponseField(payload, key, label);
  if (value == null) {
    return null;
  }
  if (value is String) {
    return value;
  }
  throw StateError('$label field "$key" must be a string or null');
}

String? _optionalNormalizedResponseString(
  Object? payload,
  String key,
  String label,
) {
  if (!_responseHasField(payload, key)) {
    return null;
  }
  final value = _nullableResponseString(payload, key, label)?.trim();
  if (value == null || value.isEmpty) {
    return null;
  }
  return value.toLowerCase();
}

int _requiredResponseInt(Object? payload, String key, String label) {
  final value = _requireResponseField(payload, key, label);
  if (value is int) {
    return value;
  }
  throw StateError('$label field "$key" must be an int');
}

int? _nullableResponseInt(Object? payload, String key, String label) {
  final value = _requireResponseField(payload, key, label);
  if (value == null) {
    return null;
  }
  if (value is int) {
    return value;
  }
  throw StateError('$label field "$key" must be an int or null');
}

int? _optionalNullableResponseInt(Object? payload, String key, String label) {
  if (!_responseHasField(payload, key)) {
    return null;
  }
  return _nullableResponseInt(payload, key, label);
}

int _optionalResponseInt(Object? payload, String key, String label) {
  if (!_responseHasField(payload, key)) {
    return 0;
  }
  return _requiredResponseInt(payload, key, label);
}

String? _optionalNullableResponseString(
  Object? payload,
  String key,
  String label,
) {
  if (!_responseHasField(payload, key)) {
    return null;
  }
  return _nullableResponseString(payload, key, label);
}

double? _optionalNullableResponseDouble(
  Object? payload,
  String key,
  String label,
) {
  if (!_responseHasField(payload, key)) {
    return null;
  }
  final value = _requireResponseField(payload, key, label);
  if (value == null) {
    return null;
  }
  if (value is num) {
    return value.toDouble();
  }
  throw StateError('$label field "$key" must be a number or null');
}

bool _requiredResponseBool(Object? payload, String key, String label) {
  final value = _requireResponseField(payload, key, label);
  if (value is bool) {
    return value;
  }
  throw StateError('$label field "$key" must be a bool');
}

bool _optionalResponseBool(Object? payload, String key, String label) {
  if (!_responseHasField(payload, key)) {
    return false;
  }
  return _requiredResponseBool(payload, key, label);
}

Map<String, Object?> _requiredResponseMap(
  Object? payload,
  String key,
  String label,
) {
  final value = _requireResponseField(payload, key, label);
  if (value is Map) {
    return Map<String, Object?>.from(value);
  }
  throw StateError('$label field "$key" must be an object');
}

Map<String, Object?>? _nullableResponseMap(
  Object? payload,
  String key,
  String label,
) {
  switch (payload) {
    case final Map data when data.containsKey(key):
      final value = data[key];
      if (value == null) {
        return null;
      }
      if (value is Map) {
        return Map<String, Object?>.from(value);
      }
      throw StateError('$label field "$key" must be an object or null');
    case final Map _:
      return null;
    default:
      throw StateError('$label returned a non-object payload');
  }
}

List<Object?> _requiredResponseList(Object? payload, String key, String label) {
  final value = _requireResponseField(payload, key, label);
  if (value is List) {
    return List<Object?>.from(value);
  }
  throw StateError('$label field "$key" must be a list');
}

List<String> _requiredResponseStringList(
  Object? payload,
  String key,
  String label,
) {
  final items = _requiredResponseList(payload, key, label);
  return items
      .map((item) {
        if (item is String && item.trim().isNotEmpty) {
          return item.trim();
        }
        throw StateError('$label field "$key" must contain non-empty strings');
      })
      .toList(growable: false);
}

List<String> _optionalResponseStringList(
  Object? payload,
  String key,
  String label,
) {
  if (!_responseHasField(payload, key)) {
    return const [];
  }
  return _requiredResponseStringList(payload, key, label);
}

void _rejectResponseFields(
  Object? payload,
  Iterable<String> keys,
  String label,
) {
  switch (payload) {
    case final Map data:
      for (final key in keys) {
        if (data.containsKey(key)) {
          throw StateError('$label must not include field "$key"');
        }
      }
    default:
      throw StateError('$label returned a non-object payload');
  }
}

ResolvedMediaData? _nullableResolvedMedia(
  Object? payload,
  String key,
  String label,
) {
  switch (payload) {
    case final Map data when data.containsKey(key):
      final value = data[key];
      if (value == null) {
        return null;
      }
      if (value is Map) {
        return ResolvedMediaData.fromJson(Map<String, dynamic>.from(value));
      }
      throw StateError('$label field "$key" must be an object or null');
    case final Map _:
      return null;
    default:
      throw StateError('$label returned a non-object payload');
  }
}

DateTime _requiredResponseUtcDateTime(
  Object? payload,
  String key,
  String label,
) {
  final value = _requireResponseField(payload, key, label);
  if (value is! String || value.isEmpty) {
    throw StateError('$label field "$key" must be an ISO datetime string');
  }
  return DateTime.parse(value);
}

DateTime? _nullableResponseUtcDateTime(
  Object? payload,
  String key,
  String label,
) {
  final value = _requireResponseField(payload, key, label);
  if (value == null) {
    return null;
  }
  if (value is! String || value.isEmpty) {
    throw StateError(
      '$label field "$key" must be an ISO datetime string or null',
    );
  }
  return DateTime.parse(value);
}

bool _responseHasField(Object? payload, String key) {
  return payload is Map && payload.containsKey(key);
}

Map<String, String> _optionalResponseStringMap(
  Object? payload,
  String key,
  String label,
) {
  if (!_responseHasField(payload, key)) {
    return const <String, String>{};
  }
  final value = _requireResponseField(payload, key, label);
  if (value is! Map) {
    throw StateError('$label field "$key" must be an object');
  }
  final result = <String, String>{};
  for (final entry in value.entries) {
    if (entry.key is! String || entry.value is! String) {
      throw StateError('$label field "$key" must contain string headers');
    }
    result[entry.key as String] = entry.value as String;
  }
  return result;
}

enum DripAuthoringMode {
  noDripImmediateAccess('no_drip_immediate_access'),
  legacyUniformDrip('legacy_uniform_drip'),
  customLessonOffsets('custom_lesson_offsets');

  const DripAuthoringMode(this.apiValue);

  final String apiValue;

  static DripAuthoringMode fromApiValue(String value) {
    for (final mode in values) {
      if (mode.apiValue == value) {
        return mode;
      }
    }
    throw StateError('Unknown drip authoring mode: $value');
  }
}

enum DripAuthoringLockReason {
  firstEnrollmentExists('first_enrollment_exists');

  const DripAuthoringLockReason(this.apiValue);

  final String apiValue;

  static DripAuthoringLockReason fromApiValue(String value) {
    for (final reason in values) {
      if (reason.apiValue == value) {
        return reason;
      }
    }
    throw StateError('Unknown drip authoring lock reason: $value');
  }
}

@immutable
class LegacyUniform {
  const LegacyUniform({required this.dripIntervalDays});

  final int dripIntervalDays;

  factory LegacyUniform.fromResponse(
    Object? payload, {
    String label = 'LegacyUniform',
  }) {
    return LegacyUniform(
      dripIntervalDays: _requiredResponseInt(
        payload,
        'drip_interval_days',
        label,
      ),
    );
  }

  Map<String, Object?> toRequest() {
    return <String, Object?>{'drip_interval_days': dripIntervalDays};
  }
}

@immutable
class CustomScheduleRow {
  const CustomScheduleRow({
    required this.lessonId,
    required this.unlockOffsetDays,
  });

  final String lessonId;
  final int unlockOffsetDays;

  factory CustomScheduleRow.fromResponse(
    Object? payload, {
    String label = 'CustomScheduleRow',
  }) {
    return CustomScheduleRow(
      lessonId: _requiredResponseString(payload, 'lesson_id', label),
      unlockOffsetDays: _requiredResponseInt(
        payload,
        'unlock_offset_days',
        label,
      ),
    );
  }

  Map<String, Object?> toRequest() {
    return <String, Object?>{
      'lesson_id': lessonId,
      'unlock_offset_days': unlockOffsetDays,
    };
  }
}

@immutable
class CustomSchedule {
  const CustomSchedule({required this.rows});

  final List<CustomScheduleRow> rows;

  factory CustomSchedule.fromResponse(
    Object? payload, {
    String label = 'CustomSchedule',
  }) {
    final items = _requiredResponseList(payload, 'rows', label);
    return CustomSchedule(
      rows: items
          .map(
            (item) =>
                CustomScheduleRow.fromResponse(item, label: '$label.rows[]'),
          )
          .toList(growable: false),
    );
  }

  Map<String, Object?> toRequest() {
    return <String, Object?>{
      'rows': rows.map((row) => row.toRequest()).toList(growable: false),
    };
  }
}

@immutable
class DripAuthoring {
  const DripAuthoring({
    required this.mode,
    required this.scheduleLocked,
    required this.lockReason,
    required this.legacyUniform,
    required this.customSchedule,
    this.presentation = SurfacePresentation.empty,
  });

  const DripAuthoring.immediateAccess({
    this.scheduleLocked = false,
    this.lockReason,
    this.presentation = SurfacePresentation.empty,
  }) : mode = DripAuthoringMode.noDripImmediateAccess,
       legacyUniform = null,
       customSchedule = null;

  DripAuthoring.legacyUniform({
    required int dripIntervalDays,
    this.scheduleLocked = false,
    this.lockReason,
    this.presentation = SurfacePresentation.empty,
  }) : mode = DripAuthoringMode.legacyUniformDrip,
       legacyUniform = LegacyUniform(dripIntervalDays: dripIntervalDays),
       customSchedule = null;

  DripAuthoring.custom({
    required List<CustomScheduleRow> rows,
    this.scheduleLocked = false,
    this.lockReason,
    this.presentation = SurfacePresentation.empty,
  }) : mode = DripAuthoringMode.customLessonOffsets,
       legacyUniform = null,
       customSchedule = CustomSchedule(rows: rows);

  final DripAuthoringMode mode;
  final bool scheduleLocked;
  final DripAuthoringLockReason? lockReason;
  final LegacyUniform? legacyUniform;
  final CustomSchedule? customSchedule;
  final SurfacePresentation presentation;

  bool get dripEnabled => mode == DripAuthoringMode.legacyUniformDrip;
  int? get dripIntervalDays => legacyUniform?.dripIntervalDays;
  List<CustomScheduleRow> get customScheduleRows =>
      customSchedule?.rows ?? const <CustomScheduleRow>[];

  factory DripAuthoring.fromResponse(
    Object? payload, {
    String label = 'DripAuthoring',
  }) {
    final mode = DripAuthoringMode.fromApiValue(
      _requiredResponseString(payload, 'mode', label),
    );
    final lockReasonRaw = _nullableResponseString(
      payload,
      'lock_reason',
      label,
    );
    final lockReason = lockReasonRaw == null
        ? null
        : DripAuthoringLockReason.fromApiValue(lockReasonRaw);
    final legacyUniformPayload = _nullableResponseMap(
      payload,
      'legacy_uniform',
      label,
    );
    final customSchedulePayload = _nullableResponseMap(
      payload,
      'custom_schedule',
      label,
    );
    return DripAuthoring(
      mode: mode,
      scheduleLocked: _requiredResponseBool(payload, 'schedule_locked', label),
      lockReason: lockReason,
      legacyUniform: legacyUniformPayload == null
          ? null
          : LegacyUniform.fromResponse(
              legacyUniformPayload,
              label: '$label.legacy_uniform',
            ),
      customSchedule: customSchedulePayload == null
          ? null
          : CustomSchedule.fromResponse(
              customSchedulePayload,
              label: '$label.custom_schedule',
            ),
      presentation: !_responseHasField(payload, 'presentation')
          ? SurfacePresentation.empty
          : SurfacePresentation.fromResponse(
              _requiredResponseMap(payload, 'presentation', label),
            ),
    );
  }
}

DripAuthoring _legacyCourseDripAuthoring({
  required bool dripEnabled,
  required int? dripIntervalDays,
  bool scheduleLocked = false,
  DripAuthoringLockReason? lockReason,
}) {
  if (!dripEnabled) {
    return DripAuthoring.immediateAccess(
      scheduleLocked: scheduleLocked,
      lockReason: lockReason,
    );
  }
  if (dripIntervalDays == null || dripIntervalDays <= 0) {
    throw StateError('dripIntervalDays is required when dripEnabled is true');
  }
  return DripAuthoring.legacyUniform(
    dripIntervalDays: dripIntervalDays,
    scheduleLocked: scheduleLocked,
    lockReason: lockReason,
  );
}

DripAuthoring _courseDripAuthoringFromResponse(Object? payload, String label) {
  if (_responseHasField(payload, 'drip_authoring')) {
    return DripAuthoring.fromResponse(
      _requiredResponseMap(payload, 'drip_authoring', label),
      label: '$label.drip_authoring',
    );
  }
  return _legacyCourseDripAuthoring(
    dripEnabled: _requiredResponseBool(payload, 'drip_enabled', label),
    dripIntervalDays: _nullableResponseInt(
      payload,
      'drip_interval_days',
      label,
    ),
  );
}

DripAuthoring _copyCourseDripAuthoring(
  DripAuthoring current, {
  bool? dripEnabled,
  int? dripIntervalDays,
  bool clearDripIntervalDays = false,
}) {
  if (dripEnabled == null &&
      dripIntervalDays == null &&
      clearDripIntervalDays == false) {
    return current;
  }

  final nextDripEnabled =
      dripEnabled ??
      (clearDripIntervalDays
          ? false
          : (dripIntervalDays != null ? true : current.dripEnabled));
  if (!nextDripEnabled) {
    return DripAuthoring.immediateAccess(
      scheduleLocked: current.scheduleLocked,
      lockReason: current.lockReason,
    );
  }

  final nextIntervalDays = clearDripIntervalDays
      ? null
      : (dripIntervalDays ?? current.legacyUniform?.dripIntervalDays);
  if (nextIntervalDays == null || nextIntervalDays <= 0) {
    throw StateError('dripIntervalDays is required for legacy drip mode');
  }
  return DripAuthoring.legacyUniform(
    dripIntervalDays: nextIntervalDays,
    scheduleLocked: current.scheduleLocked,
    lockReason: current.lockReason,
  );
}

@immutable
class CourseCore {
  const CourseCore({
    required this.id,
    required this.title,
    required this.slug,
    required this.courseGroupId,
    required this.groupPosition,
    DripAuthoring? dripAuthoring,
    bool dripEnabled = false,
    int? dripIntervalDays,
    required this.coverMediaId,
    required this.cover,
  }) : assert(
         !dripEnabled || (dripIntervalDays != null && dripIntervalDays > 0),
         'dripIntervalDays is required when dripEnabled is true',
       ),
       _dripAuthoring = dripAuthoring,
       _dripEnabled = dripEnabled,
       _dripIntervalDays = dripIntervalDays;

  final String id;
  final String title;
  final String slug;
  final String courseGroupId;
  final int groupPosition;
  final DripAuthoring? _dripAuthoring;
  final bool _dripEnabled;
  final int? _dripIntervalDays;
  final String? coverMediaId;
  final CourseCoverData? cover;

  DripAuthoring get dripAuthoring =>
      _dripAuthoring ??
      _legacyCourseDripAuthoring(
        dripEnabled: _dripEnabled,
        dripIntervalDays: _dripIntervalDays,
      );
  bool get dripEnabled => _dripAuthoring?.dripEnabled ?? _dripEnabled;
  int? get dripIntervalDays =>
      _dripAuthoring?.dripIntervalDays ?? _dripIntervalDays;
}

@immutable
class CourseFamilyStudio {
  const CourseFamilyStudio({
    required this.id,
    required this.name,
    required this.teacherId,
    required this.createdAt,
    required this.courseCount,
  });

  final String id;
  final String name;
  final String teacherId;
  final DateTime createdAt;
  final int courseCount;

  factory CourseFamilyStudio.fromResponse(
    Object? payload, {
    String label = 'CourseFamily',
  }) {
    return CourseFamilyStudio(
      id: _requiredResponseString(payload, 'id', label),
      name: _requiredResponseString(payload, 'name', label),
      teacherId: _requiredResponseString(payload, 'teacher_id', label),
      createdAt: _requiredResponseUtcDateTime(payload, 'created_at', label),
      courseCount: _requiredResponseInt(payload, 'course_count', label),
    );
  }
}

@immutable
class StudioClassroom {
  const StudioClassroom({
    required this.classroomId,
    required this.courseGroupId,
    required this.courseId,
    required this.lessonId,
    required this.classroomStatus,
  });

  final String classroomId;
  final String courseGroupId;
  final String? courseId;
  final String? lessonId;
  final String classroomStatus;

  bool get isActive => classroomStatus == 'active';

  factory StudioClassroom.fromResponse(
    Object? payload, {
    String label = 'StudioClassroom',
  }) {
    return StudioClassroom(
      classroomId: _requiredResponseString(payload, 'classroom_id', label),
      courseGroupId: _requiredResponseString(payload, 'course_group_id', label),
      courseId: _nullableResponseString(payload, 'course_id', label),
      lessonId: _nullableResponseString(payload, 'lesson_id', label),
      classroomStatus: _requiredResponseString(
        payload,
        'classroom_status',
        label,
      ),
    );
  }
}

@immutable
class StudioClassroomCreateResult {
  const StudioClassroomCreateResult({required this.classroom});

  final StudioClassroom classroom;

  factory StudioClassroomCreateResult.fromResponse(
    Object? payload, {
    String label = 'StudioClassroomCreateResult',
  }) {
    return StudioClassroomCreateResult(
      classroom: StudioClassroom.fromResponse(
        _requiredResponseMap(payload, 'classroom', label),
        label: '$label.classroom',
      ),
    );
  }
}

@immutable
class StudioGatheringAudienceDefinition {
  const StudioGatheringAudienceDefinition({
    required this.audienceType,
    required this.criteria,
  });

  final String audienceType;
  final Map<String, Object?> criteria;

  Map<String, Object?> toRequestJson() {
    return <String, Object?>{
      'audience_type': audienceType,
      'criteria': Map<String, Object?>.from(criteria),
    };
  }
}

@immutable
class StudioGatheringAudienceSelection {
  const StudioGatheringAudienceSelection({
    this.allRegisteredAccounts = false,
    this.classroomIds = const <String>[],
    this.courseFamilyIds = const <String>[],
    this.audienceGroups = const <StudioGatheringAudienceGroupOption>[],
  });

  final bool allRegisteredAccounts;
  final List<String> classroomIds;
  final List<String> courseFamilyIds;
  final List<StudioGatheringAudienceGroupOption> audienceGroups;

  bool get isEmpty =>
      !allRegisteredAccounts && classroomIds.isEmpty && courseFamilyIds.isEmpty && audienceGroups.isEmpty;

  Map<String, Object?> toRequestJson() {
    return <String, Object?>{
      if (allRegisteredAccounts) 'all_registered_accounts': true,
      'classroom_ids': List<String>.from(classroomIds),
      'course_family_ids': List<String>.from(courseFamilyIds),
      'audience_groups': audienceGroups
          .map((option) => option.toSelectorJson())
          .toList(),
    };
  }
}

@immutable
class StudioGatheringAudienceCourseFamilyOption {
  const StudioGatheringAudienceCourseFamilyOption({
    required this.courseFamilyId,
    required this.label,
    required this.classroomCount,
    required this.learnerCount,
  });

  final String courseFamilyId;
  final String label;
  final int classroomCount;
  final int learnerCount;

  factory StudioGatheringAudienceCourseFamilyOption.fromResponse(
    Object? payload, {
    String label = 'StudioGatheringAudienceCourseFamilyOption',
  }) {
    return StudioGatheringAudienceCourseFamilyOption(
      courseFamilyId: _requiredResponseString(
        payload,
        'course_family_id',
        label,
      ),
      label: _requiredResponseString(payload, 'label', label),
      classroomCount: _optionalResponseInt(payload, 'classroom_count', label),
      learnerCount: _optionalResponseInt(payload, 'learner_count', label),
    );
  }
}

@immutable
class StudioGatheringAudienceGroupOption {
  const StudioGatheringAudienceGroupOption({
    required this.audienceType,
    required this.label,
    required this.criteria,
    required this.classroomCount,
    required this.learnerCount,
  });

  final String audienceType;
  final String label;
  final Map<String, Object?> criteria;
  final int classroomCount;
  final int learnerCount;

  String get stableKey => '$audienceType:${criteria.toString()}';

  StudioGatheringAudienceDefinition get definition =>
      StudioGatheringAudienceDefinition(
        audienceType: audienceType,
        criteria: criteria,
      );

  Map<String, Object?> toSelectorJson() {
    return <String, Object?>{
      'audience_type': audienceType,
      'criteria': Map<String, Object?>.from(criteria),
    };
  }

  factory StudioGatheringAudienceGroupOption.fromResponse(
    Object? payload, {
    String label = 'StudioGatheringAudienceGroupOption',
  }) {
    return StudioGatheringAudienceGroupOption(
      audienceType: _requiredResponseString(payload, 'audience_type', label),
      label: _requiredResponseString(payload, 'label', label),
      criteria: _requiredResponseMap(payload, 'criteria', label),
      classroomCount: _optionalResponseInt(payload, 'classroom_count', label),
      learnerCount: _optionalResponseInt(payload, 'learner_count', label),
    );
  }
}

@immutable
class StudioGatheringAudienceOptions {
  const StudioGatheringAudienceOptions({
    this.supportsAllRegisteredAccounts = false,
    required this.courseFamilies,
    required this.audienceGroups,
  });

  final bool supportsAllRegisteredAccounts;
  final List<StudioGatheringAudienceCourseFamilyOption> courseFamilies;
  final List<StudioGatheringAudienceGroupOption> audienceGroups;

  factory StudioGatheringAudienceOptions.fromResponse(
    Object? payload, {
    String label = 'StudioGatheringAudienceOptions',
  }) {
    final courseFamilies =
        _requiredResponseList(payload, 'course_families', label)
            .map((item) {
              return StudioGatheringAudienceCourseFamilyOption.fromResponse(
                item,
                label: '$label.course_families.item',
              );
            })
            .toList(growable: false);
    final audienceGroups =
        _requiredResponseList(payload, 'audience_groups', label)
            .map((item) {
              return StudioGatheringAudienceGroupOption.fromResponse(
                item,
                label: '$label.audience_groups.item',
              );
            })
            .toList(growable: false);
    return StudioGatheringAudienceOptions(
      supportsAllRegisteredAccounts: payload is Map && payload['supports_all_registered_accounts'] == true,
      courseFamilies: courseFamilies,
      audienceGroups: audienceGroups,
    );
  }
}

@immutable
class StudioGatheringAudiencePreviewClassroom {
  const StudioGatheringAudiencePreviewClassroom({
    required this.classroomId,
    required this.label,
    required this.learnerCount,
    required this.purchaseSourcedLearnerCount,
  });

  final String classroomId;
  final String label;
  final int learnerCount;
  final int purchaseSourcedLearnerCount;

  factory StudioGatheringAudiencePreviewClassroom.fromResponse(
    Object? payload, {
    String label = 'StudioGatheringAudiencePreviewClassroom',
  }) {
    return StudioGatheringAudiencePreviewClassroom(
      classroomId: _requiredResponseString(payload, 'classroom_id', label),
      label: _optionalNullableResponseString(payload, 'label', label) ?? '',
      learnerCount: _optionalResponseInt(payload, 'learner_count', label),
      purchaseSourcedLearnerCount: _optionalResponseInt(
        payload,
        'purchase_sourced_learner_count',
        label,
      ),
    );
  }
}

@immutable
class StudioGatheringAudiencePreview {
  const StudioGatheringAudiencePreview({
    required this.audienceType,
    required this.audienceSource,
    required this.classrooms,
    required this.learnerCount,
    required this.purchaseSourcedLearnerCount,
    required this.learnerSubjectIds,
    required this.audienceFingerprint,
    this.isRegisteredInvitation = false,
  });

  final String audienceType;
  final String audienceSource;
  final List<StudioGatheringAudiencePreviewClassroom> classrooms;
  final int learnerCount;
  final int purchaseSourcedLearnerCount;
  final List<String> learnerSubjectIds;
  final String audienceFingerprint;
  final bool isRegisteredInvitation;

  bool get isCurrentClassroomFallback => audienceSource == 'current_classroom';

  Map<String, Object?> toConfirmationJson() {
    return <String, Object?>{
      'audience_fingerprint': audienceFingerprint,
      'learner_subject_ids': List<String>.from(learnerSubjectIds),
      'classroom_ids': classrooms
          .map((classroom) => classroom.classroomId)
          .toList(growable: false),
    };
  }

  factory StudioGatheringAudiencePreview.fromResponse(
    Object? payload, {
    String label = 'StudioGatheringAudiencePreview',
  }) {
    final classrooms = _requiredResponseList(payload, 'classrooms', label)
        .map((item) {
          return StudioGatheringAudiencePreviewClassroom.fromResponse(
            item,
            label: '$label.classrooms.item',
          );
        })
        .toList(growable: false);
    final learnerSubjectIds = _requiredResponseList(
      payload,
      'learner_subject_ids',
      label,
    ).map((item) => item.toString()).toList(growable: false);
    return StudioGatheringAudiencePreview(
      isRegisteredInvitation: payload is Map && payload['criteria'] is Map && payload['criteria']['dynamic_key'] == 'all_registered_accounts',
      audienceType: _requiredResponseString(payload, 'audience_type', label),
      audienceSource: _requiredResponseString(
        payload,
        'audience_source',
        label,
      ),
      classrooms: classrooms,
      learnerCount: _optionalResponseInt(payload, 'learner_count', label),
      purchaseSourcedLearnerCount: _optionalResponseInt(
        payload,
        'purchase_sourced_learner_count',
        label,
      ),
      learnerSubjectIds: learnerSubjectIds,
      audienceFingerprint: _requiredResponseString(
        payload,
        'audience_fingerprint',
        label,
      ),
    );
  }
}

@immutable
class StudioGatheringAudienceDifference {
  const StudioGatheringAudienceDifference({
    required this.addedLearnerCount,
    required this.removedLearnerCount,
    required this.addedClassroomLabels,
    required this.removedClassroomLabels,
  });

  final int addedLearnerCount;
  final int removedLearnerCount;
  final List<String> addedClassroomLabels;
  final List<String> removedClassroomLabels;

  static List<String> _classroomLabels(Object? payload, String key) {
    final raw = payload is Map<String, Object?> ? payload[key] : null;
    if (raw is! List) {
      return const <String>[];
    }
    return raw
        .map((item) {
          if (item is! Map) {
            return '';
          }
          final label = item['label'];
          return label is String ? label : '';
        })
        .where((label) => label.isNotEmpty)
        .toList(growable: false);
  }

  static int _length(Object? payload, String key) {
    final raw = payload is Map<String, Object?> ? payload[key] : null;
    return raw is List ? raw.length : 0;
  }

  factory StudioGatheringAudienceDifference.fromResponse(Object? payload) {
    return StudioGatheringAudienceDifference(
      addedLearnerCount: _length(payload, 'added_learners'),
      removedLearnerCount: _length(payload, 'removed_learners'),
      addedClassroomLabels: _classroomLabels(payload, 'added_classrooms'),
      removedClassroomLabels: _classroomLabels(payload, 'removed_classrooms'),
    );
  }
}

class StudioGatheringAudienceStaleException implements Exception {
  const StudioGatheringAudienceStaleException({
    required this.audience,
    required this.difference,
  });

  final StudioGatheringAudiencePreview audience;
  final StudioGatheringAudienceDifference difference;

  static const String code = 'audience_confirmation_stale';

  static StudioGatheringAudienceStaleException? tryParse(Object? responseData) {
    if (responseData is! Map) {
      return null;
    }
    final detail = responseData['detail'];
    if (detail is! Map || detail['code'] != code) {
      return null;
    }
    final audience = detail['audience'];
    if (audience == null) {
      return null;
    }
    return StudioGatheringAudienceStaleException(
      audience: StudioGatheringAudiencePreview.fromResponse(
        audience,
        label: 'Studio gathering audience restated',
      ),
      difference: StudioGatheringAudienceDifference.fromResponse(
        detail['difference'],
      ),
    );
  }

  @override
  String toString() =>
      'StudioGatheringAudienceStaleException(+${difference.addedLearnerCount}, '
      '-${difference.removedLearnerCount})';
}

@immutable
class StudioClassroomGathering {
  const StudioClassroomGathering({
    required this.gatheringId,
    required this.classroomId,
    required this.title,
    required this.description,
    required this.startsAt,
    required this.endsAt,
    required this.durationMinutes,
    required this.gatheringStatus,
  });

  final String gatheringId;
  final String classroomId;
  final String? title;
  final String? description;
  final DateTime startsAt;
  final DateTime endsAt;
  final int durationMinutes;
  final String gatheringStatus;

  factory StudioClassroomGathering.fromResponse(
    Object? payload, {
    String label = 'StudioClassroomGathering',
  }) {
    return StudioClassroomGathering(
      gatheringId: _requiredResponseString(payload, 'gathering_id', label),
      classroomId: _requiredResponseString(payload, 'classroom_id', label),
      title: _nullableResponseString(payload, 'title', label),
      description: _nullableResponseString(payload, 'description', label),
      startsAt: _requiredResponseUtcDateTime(payload, 'starts_at', label),
      endsAt: _requiredResponseUtcDateTime(payload, 'ends_at', label),
      durationMinutes: _requiredResponseInt(payload, 'duration_minutes', label),
      gatheringStatus: _requiredResponseString(
        payload,
        'gathering_status',
        label,
      ),
    );
  }
}

@immutable
class StudioClassroomGatheringMutationResult {
  const StudioClassroomGatheringMutationResult({
    required this.classroom,
    required this.gathering,
  });

  final StudioClassroom classroom;
  final StudioClassroomGathering gathering;

  factory StudioClassroomGatheringMutationResult.fromResponse(
    Object? payload, {
    String label = 'StudioClassroomGatheringMutationResult',
  }) {
    return StudioClassroomGatheringMutationResult(
      classroom: StudioClassroom.fromResponse(
        _requiredResponseMap(payload, 'classroom', label),
        label: '$label.classroom',
      ),
      gathering: StudioClassroomGathering.fromResponse(
        _requiredResponseMap(payload, 'gathering', label),
        label: '$label.gathering',
      ),
    );
  }
}

@immutable
class BookingCalendarProjection {
  const BookingCalendarProjection({
    required this.viewMode,
    required this.rangeStartAt,
    required this.rangeEndAt,
    required this.bookings,
  });

  final String viewMode;
  final DateTime rangeStartAt;
  final DateTime rangeEndAt;
  final List<BookingCalendarBlock> bookings;

  factory BookingCalendarProjection.fromResponse(
    Object? payload, {
    String label = 'BookingCalendarProjection',
  }) {
    final bookings = _requiredResponseList(payload, 'bookings', label)
        .map(
          (item) =>
              BookingCalendarBlock.fromResponse(item, label: '$label.bookings'),
        )
        .toList(growable: false);
    return BookingCalendarProjection(
      viewMode: _requiredResponseString(payload, 'view_mode', label),
      rangeStartAt: _requiredResponseUtcDateTime(
        payload,
        'range_start_at',
        label,
      ),
      rangeEndAt: _requiredResponseUtcDateTime(payload, 'range_end_at', label),
      bookings: bookings,
    );
  }
}

@immutable
class BookingCalendarBlock {
  const BookingCalendarBlock({
    required this.bookingId,
    required this.classroomId,
    required this.teacherId,
    required this.ownership,
    required this.scheduledStartAt,
    required this.scheduledEndAt,
    required this.durationMinutes,
    required this.bookingStatus,
    required this.visibilityLevel,
    required this.advisory,
  });

  final String bookingId;
  final String classroomId;
  final String teacherId;
  final String ownership;
  final DateTime scheduledStartAt;
  final DateTime scheduledEndAt;
  final int durationMinutes;
  final String bookingStatus;
  final String visibilityLevel;
  final Map<String, Object?> advisory;

  factory BookingCalendarBlock.fromResponse(
    Object? payload, {
    String label = 'BookingCalendarBlock',
  }) {
    return BookingCalendarBlock(
      bookingId: _requiredResponseString(payload, 'booking_id', label),
      classroomId: _requiredResponseString(payload, 'classroom_id', label),
      teacherId: _requiredResponseString(payload, 'teacher_id', label),
      ownership: _requiredResponseString(payload, 'ownership', label),
      scheduledStartAt: _requiredResponseUtcDateTime(
        payload,
        'scheduled_start_at',
        label,
      ),
      scheduledEndAt: _requiredResponseUtcDateTime(
        payload,
        'scheduled_end_at',
        label,
      ),
      durationMinutes: _requiredResponseInt(payload, 'duration_minutes', label),
      bookingStatus: _requiredResponseString(payload, 'booking_status', label),
      visibilityLevel: _requiredResponseString(
        payload,
        'visibility_level',
        label,
      ),
      advisory: _requiredResponseMap(payload, 'advisory', label),
    );
  }
}

@immutable
class StudioClassroomLiveLifecycleResult {
  const StudioClassroomLiveLifecycleResult({
    required this.liveState,
    required this.allowedActions,
  });

  final ClassroomLiveState liveState;
  final List<String> allowedActions;

  factory StudioClassroomLiveLifecycleResult.fromResponse(
    Object? payload, {
    String label = 'StudioClassroomLiveLifecycleResult',
  }) {
    return StudioClassroomLiveLifecycleResult(
      liveState: ClassroomLiveState.fromJson(
        _requiredResponseMap(payload, 'live_state', label),
      ),
      allowedActions: _requiredResponseStringList(
        payload,
        'allowed_actions',
        label,
      ),
    );
  }
}

@immutable
class StudioClassroomRecordingControlResult {
  const StudioClassroomRecordingControlResult({
    required this.classroomId,
    required this.gatheringId,
    required this.recordingStatus,
    required this.allowedActions,
    required this.reasonCode,
  });

  final String classroomId;
  final String gatheringId;
  final String recordingStatus;
  final List<String> allowedActions;
  final String? reasonCode;

  factory StudioClassroomRecordingControlResult.fromResponse(
    Object? payload, {
    String label = 'StudioClassroomRecordingControlResult',
  }) {
    _rejectRecordingAuthorityLeakage(payload, label);
    final recording = _requiredResponseMap(payload, 'recording', label);
    final recordingStatus = _requiredResponseString(
      recording,
      'recording_status',
      '$label.recording',
    );
    const acceptedStatuses = <String>{
      'available',
      'unavailable',
      'starting',
      'recording',
      'stopping',
      'finalizing',
      'completed',
      'failed',
      'cancelled',
      'support_required',
    };
    if (!acceptedStatuses.contains(recordingStatus)) {
      throw StateError('$label returned an unsupported Recording meaning');
    }
    final allowedActions = _requiredResponseStringList(
      payload,
      'allowed_actions',
      label,
    );
    const acceptedActions = <String>{
      'start_recording',
      'retry_recording',
      'stop_recording',
      'withdraw_recording',
    };
    if (allowedActions.any((action) => !acceptedActions.contains(action))) {
      throw StateError('$label returned an unsupported Recording action');
    }
    return StudioClassroomRecordingControlResult(
      classroomId: _requiredResponseString(
        recording,
        'classroom_id',
        '$label.recording',
      ),
      gatheringId: _requiredResponseString(
        recording,
        'gathering_id',
        '$label.recording',
      ),
      recordingStatus: recordingStatus,
      allowedActions: allowedActions,
      reasonCode: _optionalNormalizedResponseString(
        recording,
        'reason_code',
        '$label.recording',
      ),
    );
  }
}

void _rejectRecordingAuthorityLeakage(Object? payload, String label) {
  const forbidden = <String>{
    'provider',
    'provider_name',
    'provider_status',
    'provider_room_id',
    'provider_room_name',
    'provider_egress_id',
    'provider_event_id',
    'attempt_id',
    'command_id',
    'segment_id',
    'output_descriptor',
    'storage_bucket',
    'storage_namespace',
    'storage_path',
    'object_key',
    'signed_url',
    'raw_url',
    'url',
  };
  if (payload is Map) {
    for (final entry in payload.entries) {
      final key = entry.key.toString();
      if (forbidden.contains(key)) {
        throw StateError('$label must not include field "$key"');
      }
      _rejectRecordingAuthorityLeakage(entry.value, '$label.$key');
    }
    return;
  }
  if (payload is List) {
    for (var index = 0; index < payload.length; index += 1) {
      _rejectRecordingAuthorityLeakage(payload[index], '$label[$index]');
    }
  }
}

@immutable
class StudioClassroomNotificationIntentItem {
  const StudioClassroomNotificationIntentItem({
    required this.intentId,
    required this.classroomId,
    required this.intentType,
    required this.status,
    required this.title,
    required this.message,
    required this.audienceCount,
    required this.notificationCount,
    required this.deliveryCount,
    required this.communicationIntentId,
    required this.communicationProjectionCount,
    required this.communicationProjectionIds,
    required this.reasonCode,
    required this.createdAt,
    required this.updatedAt,
  });

  final String intentId;
  final String classroomId;
  final String intentType;
  final String status;
  final String title;
  final String? message;
  final int audienceCount;
  final int notificationCount;
  final int deliveryCount;
  final String? communicationIntentId;
  final int communicationProjectionCount;
  final List<String> communicationProjectionIds;
  final String? reasonCode;
  final String createdAt;
  final String updatedAt;

  factory StudioClassroomNotificationIntentItem.fromResponse(
    Object? payload, {
    String label = 'StudioClassroomNotificationIntentItem',
  }) {
    return StudioClassroomNotificationIntentItem(
      intentId: _requiredResponseString(payload, 'intent_id', label),
      classroomId: _requiredResponseString(payload, 'classroom_id', label),
      intentType: _requiredResponseString(payload, 'intent_type', label),
      status: _requiredResponseString(payload, 'status', label),
      title: _requiredResponseString(payload, 'title', label),
      message: _nullableResponseString(payload, 'message', label),
      audienceCount: _requiredResponseInt(payload, 'audience_count', label),
      notificationCount: _requiredResponseInt(
        payload,
        'notification_count',
        label,
      ),
      deliveryCount: _requiredResponseInt(payload, 'delivery_count', label),
      communicationIntentId: _nullableResponseString(
        payload,
        'communication_intent_id',
        label,
      ),
      communicationProjectionCount: _optionalResponseInt(
        payload,
        'communication_projection_count',
        label,
      ),
      communicationProjectionIds: _optionalResponseStringList(
        payload,
        'communication_projection_ids',
        label,
      ),
      reasonCode: _nullableResponseString(payload, 'reason_code', label),
      createdAt: _requiredResponseString(payload, 'created_at', label),
      updatedAt: _requiredResponseString(payload, 'updated_at', label),
    );
  }
}

@immutable
class StudioClassroomNotificationIntentProjection {
  const StudioClassroomNotificationIntentProjection({
    required this.state,
    required this.reasonCode,
    required this.items,
    required this.allowedIntents,
  });

  final String state;
  final String reasonCode;
  final List<StudioClassroomNotificationIntentItem> items;
  final List<String> allowedIntents;

  factory StudioClassroomNotificationIntentProjection.fromResponse(
    Object? payload, {
    String label = 'StudioClassroomNotificationIntentProjection',
  }) {
    final items = _requiredResponseList(payload, 'items', label)
        .map(
          (item) => StudioClassroomNotificationIntentItem.fromResponse(
            item,
            label: '$label.items',
          ),
        )
        .toList(growable: false);
    return StudioClassroomNotificationIntentProjection(
      state: _requiredResponseString(payload, 'state', label),
      reasonCode: _requiredResponseString(payload, 'reason_code', label),
      items: items,
      allowedIntents: _requiredResponseStringList(
        payload,
        'allowed_intents',
        label,
      ),
    );
  }
}

@immutable
class StudioClassroomNotificationIntentResult {
  const StudioClassroomNotificationIntentResult({
    required this.notifications,
    required this.intent,
  });

  final StudioClassroomNotificationIntentProjection notifications;
  final StudioClassroomNotificationIntentItem? intent;

  factory StudioClassroomNotificationIntentResult.fromResponse(
    Object? payload, {
    String label = 'StudioClassroomNotificationIntentResult',
  }) {
    final data = _requiredResponseMap(payload, 'notifications', label);
    final intentPayload = _requireResponseField(payload, 'intent', label);
    return StudioClassroomNotificationIntentResult(
      notifications: StudioClassroomNotificationIntentProjection.fromResponse(
        data,
        label: '$label.notifications',
      ),
      intent: intentPayload == null
          ? null
          : StudioClassroomNotificationIntentItem.fromResponse(
              intentPayload,
              label: '$label.intent',
            ),
    );
  }
}

@immutable
class StudioCourseMaterialUploadTarget {
  const StudioCourseMaterialUploadTarget({
    required this.mediaAssetId,
    required this.assetState,
    required this.uploadSessionId,
    required this.uploadEndpoint,
    required this.uploadMethod,
    required this.uploadHeaders,
    required this.expiresAt,
    required this.completionEndpoint,
  });

  final String mediaAssetId;
  final String assetState;
  final String uploadSessionId;
  final String uploadEndpoint;
  final String uploadMethod;
  final Map<String, String> uploadHeaders;
  final DateTime expiresAt;
  final String completionEndpoint;

  bool get isDirectUploadEndpoint {
    final uri = Uri.tryParse(uploadEndpoint);
    return uri != null && uri.hasScheme;
  }

  factory StudioCourseMaterialUploadTarget.fromResponse(
    Object? payload, {
    String label = 'StudioCourseMaterialUploadTarget',
  }) {
    final mediaAssetId = _requiredResponseString(
      payload,
      'media_asset_id',
      label,
    );
    return StudioCourseMaterialUploadTarget(
      mediaAssetId: mediaAssetId,
      assetState: _requiredResponseString(payload, 'asset_state', label),
      uploadSessionId: _requiredResponseString(
        payload,
        'upload_session_id',
        label,
      ),
      uploadEndpoint: _requiredResponseString(
        payload,
        'upload_endpoint',
        label,
      ),
      uploadMethod: _requiredResponseString(payload, 'upload_method', label),
      uploadHeaders: _optionalResponseStringMap(
        payload,
        'upload_headers',
        label,
      ),
      expiresAt: _requiredResponseUtcDateTime(payload, 'expires_at', label),
      completionEndpoint: _requiredResponseString(
        payload,
        'completion_endpoint',
        label,
      ),
    );
  }
}

@immutable
class StudioCourseMaterialTeacherItem {
  const StudioCourseMaterialTeacherItem({
    required this.materialId,
    required this.versionId,
    required this.title,
    required this.description,
    required this.groupLabel,
    required this.displayOrder,
    required this.visibility,
    required this.materialStatus,
    required this.mediaType,
    required this.effectiveVersion,
    required this.publishedAt,
  });

  final String materialId;
  final String versionId;
  final String title;
  final String? description;
  final String? groupLabel;
  final int displayOrder;
  final String visibility;
  final String materialStatus;
  final String mediaType;
  final int effectiveVersion;
  final String publishedAt;

  factory StudioCourseMaterialTeacherItem.fromResponse(
    Object? payload, {
    String label = 'StudioCourseMaterialTeacherItem',
  }) {
    return StudioCourseMaterialTeacherItem(
      materialId: _requiredResponseString(payload, 'material_id', label),
      versionId: _requiredResponseString(payload, 'version_id', label),
      title: _requiredResponseString(payload, 'title', label),
      description: _nullableResponseString(payload, 'description', label),
      groupLabel: _nullableResponseString(payload, 'group_label', label),
      displayOrder: _requiredResponseInt(payload, 'display_order', label),
      visibility: _requiredResponseString(payload, 'visibility', label),
      materialStatus: _requiredResponseString(
        payload,
        'material_status',
        label,
      ),
      mediaType: _requiredResponseString(payload, 'media_type', label),
      effectiveVersion: _requiredResponseInt(
        payload,
        'effective_version',
        label,
      ),
      publishedAt: _requiredResponseString(payload, 'published_at', label),
    );
  }
}

@immutable
class StudioCourseMaterialTeacherProjection {
  const StudioCourseMaterialTeacherProjection({
    required this.state,
    required this.reasonCode,
    required this.items,
  });

  final String state;
  final String reasonCode;
  final List<StudioCourseMaterialTeacherItem> items;

  factory StudioCourseMaterialTeacherProjection.fromResponse(
    Object? payload, {
    String label = 'StudioCourseMaterialTeacherProjection',
  }) {
    final items = _requiredResponseList(payload, 'items', label)
        .map(
          (item) => StudioCourseMaterialTeacherItem.fromResponse(
            item,
            label: '$label.items',
          ),
        )
        .toList(growable: false);
    return StudioCourseMaterialTeacherProjection(
      state: _requiredResponseString(payload, 'state', label),
      reasonCode: _requiredResponseString(payload, 'reason_code', label),
      items: items,
    );
  }
}

@immutable
class StudioReplayTeacherItem {
  const StudioReplayTeacherItem({
    required this.replayId,
    required this.recordingArtifactId,
    required this.title,
    required this.description,
    required this.displayOrder,
    required this.publicationStatus,
    required this.mediaType,
    required this.publishedAt,
    required this.canPublish,
    required this.canRemove,
    required this.awaitingTeacherPublish,
  });

  final String? replayId;
  final String recordingArtifactId;
  final String title;
  final String? description;
  final int displayOrder;
  final String publicationStatus;
  final String? mediaType;
  final String? publishedAt;
  final bool canPublish;

  final bool canRemove;

  final bool awaitingTeacherPublish;

  factory StudioReplayTeacherItem.fromResponse(
    Object? payload, {
    String label = 'StudioReplayTeacherItem',
  }) {
    return StudioReplayTeacherItem(
      replayId: _nullableResponseString(payload, 'replay_id', label),
      recordingArtifactId: _requiredResponseString(
        payload,
        'recording_artifact_id',
        label,
      ),
      title: _requiredResponseString(payload, 'title', label),
      description: _nullableResponseString(payload, 'description', label),
      displayOrder: _requiredResponseInt(payload, 'display_order', label),
      publicationStatus: _requiredResponseString(
        payload,
        'publication_status',
        label,
      ),
      mediaType: _nullableResponseString(payload, 'media_type', label),
      publishedAt: _nullableResponseString(payload, 'published_at', label),
      canPublish: _requiredResponseBool(payload, 'can_publish', label),
      canRemove: _requiredResponseBool(payload, 'can_remove', label),
      awaitingTeacherPublish: _requiredResponseBool(
        payload,
        'awaiting_teacher_publish',
        label,
      ),
    );
  }
}

@immutable
class StudioReplayTeacherProjection {
  const StudioReplayTeacherProjection({
    required this.state,
    required this.reasonCode,
    required this.items,
  });

  final String state;
  final String reasonCode;
  final List<StudioReplayTeacherItem> items;

  factory StudioReplayTeacherProjection.fromResponse(
    Object? payload, {
    String label = 'StudioReplayTeacherProjection',
  }) {
    final items = _requiredResponseList(payload, 'items', label)
        .map(
          (item) =>
              StudioReplayTeacherItem.fromResponse(item, label: '$label.items'),
        )
        .toList(growable: false);
    return StudioReplayTeacherProjection(
      state: _requiredResponseString(payload, 'state', label),
      reasonCode: _requiredResponseString(payload, 'reason_code', label),
      items: items,
    );
  }
}

@immutable
class StudioTeacherReplayPreparation {
  const StudioTeacherReplayPreparation({
    required this.state,
    required this.reasonCode,
    this.label,
    this.detail,
  });

  final String state;
  final String reasonCode;
  final String? label;
  final String? detail;

  bool get isSilent => state.trim() == 'silent';

  bool get backendCanStillMove =>
      const {'processing', 'pending'}.contains(state.trim());

  factory StudioTeacherReplayPreparation.fromResponse(
    Object? payload, {
    String label = 'StudioTeacherReplayPreparation',
  }) {
    return StudioTeacherReplayPreparation(
      state: _requiredResponseString(payload, 'state', label),
      reasonCode: _requiredResponseString(payload, 'reason_code', label),
      label: _optionalNullableResponseString(payload, 'label', label),
      detail: _optionalNullableResponseString(payload, 'detail', label),
    );
  }
}

@immutable
class CourseStudio extends CourseCore {
  const CourseStudio({
    required super.id,
    required super.title,
    required super.slug,
    required super.courseGroupId,
    required super.groupPosition,
    super.dripAuthoring,
    super.dripEnabled = false,
    super.dripIntervalDays,
    required super.coverMediaId,
    required super.cover,
    required this.priceAmountCents,
    this.requiredEnrollmentSource,
  });

  final int? priceAmountCents;
  final String? requiredEnrollmentSource;

  factory CourseStudio.fromResponse(
    Object? payload, {
    String label = 'Course',
  }) {
    final dripAuthoring = _courseDripAuthoringFromResponse(payload, label);
    return CourseStudio(
      id: _requiredResponseString(payload, 'id', label),
      title: _requiredResponseString(payload, 'title', label),
      slug: _requiredResponseString(payload, 'slug', label),
      courseGroupId: _requiredResponseString(payload, 'course_group_id', label),
      groupPosition: _requiredResponseInt(payload, 'group_position', label),
      dripAuthoring: dripAuthoring,
      coverMediaId: _nullableResponseString(payload, 'cover_media_id', label),
      cover: switch (_requireResponseField(payload, 'cover', label)) {
        null => null,
        final Map<String, dynamic> data => CourseCoverData.fromJson(data),
        final Map data => CourseCoverData.fromJson(
          Map<String, dynamic>.from(data),
        ),
        final Object _ => throw StateError(
          '$label field "cover" must be an object or null',
        ),
      },
      priceAmountCents: _nullableResponseInt(
        payload,
        'price_amount_cents',
        label,
      ),
      requiredEnrollmentSource: _optionalNormalizedResponseString(
        payload,
        'required_enrollment_source',
        label,
      ),
    );
  }

  CourseStudio copyWith({
    String? id,
    String? title,
    String? slug,
    String? courseGroupId,
    int? groupPosition,
    DripAuthoring? dripAuthoring,
    bool? dripEnabled,
    int? dripIntervalDays,
    String? coverMediaId,
    CourseCoverData? cover,
    int? priceAmountCents,
    String? requiredEnrollmentSource,
    bool clearCourseGroupId = false,
    bool clearDripIntervalDays = false,
    bool clearCoverMediaId = false,
    bool clearCover = false,
    bool clearPriceAmountCents = false,
  }) {
    final nextDripAuthoring =
        dripAuthoring ??
        _copyCourseDripAuthoring(
          this.dripAuthoring,
          dripEnabled: dripEnabled,
          dripIntervalDays: dripIntervalDays,
          clearDripIntervalDays: clearDripIntervalDays,
        );
    return CourseStudio(
      id: id ?? this.id,
      title: title ?? this.title,
      slug: slug ?? this.slug,
      courseGroupId: clearCourseGroupId
          ? ''
          : (courseGroupId ?? this.courseGroupId),
      groupPosition: groupPosition ?? this.groupPosition,
      dripAuthoring: nextDripAuthoring,
      coverMediaId: clearCoverMediaId
          ? null
          : (coverMediaId ?? this.coverMediaId),
      cover: clearCover ? null : (cover ?? this.cover),
      priceAmountCents: clearPriceAmountCents
          ? null
          : (priceAmountCents ?? this.priceAmountCents),
      requiredEnrollmentSource:
          requiredEnrollmentSource ?? this.requiredEnrollmentSource,
    );
  }
}

@immutable
class CoursePublishStripe {
  const CoursePublishStripe({
    required this.isRequired,
    required this.productId,
    required this.priceId,
    required this.mappingVerified,
  });

  final bool isRequired;
  final String? productId;
  final String? priceId;
  final bool mappingVerified;

  factory CoursePublishStripe.fromResponse(
    Object? payload, {
    String label = 'CoursePublishStripe',
  }) {
    return CoursePublishStripe(
      isRequired: _requiredResponseBool(payload, 'required', label),
      productId: _nullableResponseString(payload, 'product_id', label),
      priceId: _nullableResponseString(payload, 'price_id', label),
      mappingVerified: _requiredResponseBool(
        payload,
        'mapping_verified',
        label,
      ),
    );
  }
}

@immutable
class CoursePublishDiscovery {
  const CoursePublishDiscovery({
    required this.catalogEligible,
    required this.homeEntryEligible,
  });

  final bool catalogEligible;
  final bool homeEntryEligible;

  factory CoursePublishDiscovery.fromResponse(
    Object? payload, {
    String label = 'CoursePublishDiscovery',
  }) {
    return CoursePublishDiscovery(
      catalogEligible: _requiredResponseBool(
        payload,
        'catalog_eligible',
        label,
      ),
      homeEntryEligible: _requiredResponseBool(
        payload,
        'home_entry_eligible',
        label,
      ),
    );
  }
}

@immutable
class CoursePublishResult {
  const CoursePublishResult({
    required this.operation,
    required this.requestId,
    required this.operationId,
    required this.courseId,
    required this.status,
    required this.phase,
    required this.alreadyPublished,
    required this.dbCommitted,
    required this.visibility,
    required this.contentReady,
    required this.sellable,
    required this.stripe,
    required this.discovery,
  });

  final String operation;
  final String requestId;
  final String operationId;
  final String courseId;
  final String status;
  final String phase;
  final bool alreadyPublished;
  final bool dbCommitted;
  final String visibility;
  final bool contentReady;
  final bool sellable;
  final CoursePublishStripe stripe;
  final CoursePublishDiscovery discovery;

  bool isCompletedFor(String expectedCourseId) {
    return operation == 'course_publish' &&
        status == 'completed' &&
        phase == 'published' &&
        dbCommitted &&
        courseId == expectedCourseId;
  }

  factory CoursePublishResult.fromResponse(
    Object? payload, {
    String label = 'CoursePublishResult',
  }) {
    final stripePayload = _requireResponseField(payload, 'stripe', label);
    final discoveryPayload = _requireResponseField(payload, 'discovery', label);
    final operation = _requiredResponseString(payload, 'operation', label);
    final status = _requiredResponseString(payload, 'status', label);
    final phase = _requiredResponseString(payload, 'phase', label);
    if (operation != 'course_publish') {
      throw StateError('$label field "operation" must be course_publish');
    }
    if (status != 'completed' && status != 'not_completed') {
      throw StateError('$label field "status" is not a publish status');
    }
    if (phase != 'published' && phase != 'not_published') {
      throw StateError('$label field "phase" is not a publish phase');
    }
    return CoursePublishResult(
      operation: operation,
      requestId: _requiredResponseString(payload, 'request_id', label),
      operationId: _requiredResponseString(payload, 'operation_id', label),
      courseId: _requiredResponseString(payload, 'course_id', label),
      status: status,
      phase: phase,
      alreadyPublished: _requiredResponseBool(
        payload,
        'already_published',
        label,
      ),
      dbCommitted: _requiredResponseBool(payload, 'db_committed', label),
      visibility: _requiredResponseString(payload, 'visibility', label),
      contentReady: _requiredResponseBool(payload, 'content_ready', label),
      sellable: _requiredResponseBool(payload, 'sellable', label),
      stripe: CoursePublishStripe.fromResponse(
        stripePayload,
        label: '$label.stripe',
      ),
      discovery: CoursePublishDiscovery.fromResponse(
        discoveryPayload,
        label: '$label.discovery',
      ),
    );
  }
}

@immutable
class StudioCoursePublicContent {
  const StudioCoursePublicContent({
    required this.courseId,
    required this.description,
  });

  final String courseId;
  final String description;

  factory StudioCoursePublicContent.fromResponse(
    Object? payload, {
    String label = 'StudioCoursePublicContent',
  }) {
    return StudioCoursePublicContent(
      courseId: _requiredResponseString(payload, 'course_id', label),
      description: _requiredResponseText(payload, 'description', label),
    );
  }
}

@immutable
class LessonStudio {
  const LessonStudio({
    required this.id,
    required this.courseId,
    required this.lessonTitle,
    required this.position,
  });

  final String id;
  final String courseId;
  final String lessonTitle;
  final int position;

  factory LessonStudio.fromResponse(
    Object? payload, {
    String label = 'StudioLesson',
  }) {
    _rejectResponseFields(payload, const [
      'content_markdown',
      'content_document',
      'media',
      'etag',
    ], label);
    return LessonStudio(
      id: _requiredResponseString(payload, 'id', label),
      courseId: _requiredResponseString(payload, 'course_id', label),
      lessonTitle: _requiredResponseString(payload, 'lesson_title', label),
      position: _requiredResponseInt(payload, 'position', label),
    );
  }

  LessonStudio copyWith({
    String? id,
    String? courseId,
    String? lessonTitle,
    int? position,
  }) {
    return LessonStudio(
      id: id ?? this.id,
      courseId: courseId ?? this.courseId,
      lessonTitle: lessonTitle ?? this.lessonTitle,
      position: position ?? this.position,
    );
  }
}

@immutable
class StudioLessonExercise {
  const StudioLessonExercise({
    required this.id,
    required this.lessonId,
    required this.exerciseTitle,
    required this.position,
    required this.unlockOffsetDays,
  });

  final String id;
  final String lessonId;
  final String exerciseTitle;
  final int position;
  final int unlockOffsetDays;

  factory StudioLessonExercise.fromResponse(
    Object? payload, {
    String label = 'StudioLessonExercise',
  }) {
    _rejectResponseFields(payload, const [
      'lesson_media_id',
      'content_document',
      'media',
      'etag',
    ], label);
    return StudioLessonExercise(
      id: _requiredResponseString(payload, 'id', label),
      lessonId: _requiredResponseString(payload, 'lesson_id', label),
      exerciseTitle: _requiredResponseString(payload, 'exercise_title', label),
      position: _requiredResponseInt(payload, 'position', label),
      unlockOffsetDays: _requiredResponseInt(
        payload,
        'unlock_offset_days',
        label,
      ),
    );
  }

  StudioLessonExercise copyWith({
    String? id,
    String? lessonId,
    String? exerciseTitle,
    int? position,
    int? unlockOffsetDays,
  }) {
    return StudioLessonExercise(
      id: id ?? this.id,
      lessonId: lessonId ?? this.lessonId,
      exerciseTitle: exerciseTitle ?? this.exerciseTitle,
      position: position ?? this.position,
      unlockOffsetDays: unlockOffsetDays ?? this.unlockOffsetDays,
    );
  }
}

@immutable
class StudioLessonContentMediaItem {
  const StudioLessonContentMediaItem({
    required this.lessonMediaId,
    required this.position,
    required this.mediaType,
    required this.state,
    this.mediaAssetId,
    this.displayOrientation,
  });

  final String lessonMediaId;
  final int position;
  final String mediaType;
  final String state;
  final String? mediaAssetId;
  final LessonVideoDisplayOrientation? displayOrientation;

  factory StudioLessonContentMediaItem.fromResponse(Object? payload) {
    _rejectResponseFields(payload, const [
      'exercise_media_id',
    ], 'StudioLessonContentMediaItem');
    final mediaType = _requiredResponseString(
      payload,
      'media_type',
      'StudioLessonContentMediaItem',
    );
    return StudioLessonContentMediaItem(
      lessonMediaId: _requiredResponseString(
        payload,
        'lesson_media_id',
        'StudioLessonContentMediaItem',
      ),
      position: _requiredResponseInt(
        payload,
        'position',
        'StudioLessonContentMediaItem',
      ),
      mediaType: mediaType,
      state: _requiredResponseString(
        payload,
        'state',
        'StudioLessonContentMediaItem',
      ),
      mediaAssetId: _nullableResponseString(
        payload,
        'media_asset_id',
        'StudioLessonContentMediaItem',
      ),
      displayOrientation: LessonVideoDisplayOrientation.fromPlacementPayload(
        payload,
        mediaType: mediaType,
        label: 'StudioLessonContentMediaItem',
      ),
    );
  }
}

@immutable
class StudioExerciseMediaItem {
  const StudioExerciseMediaItem({
    required this.exerciseMediaId,
    required this.exerciseId,
    required this.position,
    required this.mediaType,
    required this.state,
    required this.previewReady,
    this.mediaAssetId,
    this.media,
    this.originalName,
    this.pipelineStage,
  });

  final String exerciseMediaId;
  final String exerciseId;
  final int position;
  final String mediaType;
  final String state;
  final bool previewReady;
  final String? mediaAssetId;
  final ResolvedMediaData? media;
  final String? originalName;
  final String? pipelineStage;

  String get assetState => state.trim().toLowerCase();

  bool get hasReadyResolvedMedia {
    final resolvedUrl = media?.resolvedUrl?.trim();
    final mediaState = media?.state.trim().toLowerCase();
    return assetState == 'ready' &&
        media != null &&
        mediaState == 'ready' &&
        resolvedUrl != null &&
        resolvedUrl.isNotEmpty;
  }

  bool get isPendingPipelineState =>
      assetState == 'uploaded' || assetState == 'processing';

  bool get isFailedPipelineState => assetState == 'failed';

  factory StudioExerciseMediaItem.fromResponse(Object? payload) {
    _rejectResponseFields(payload, const [
      'lesson_media_id',
    ], 'StudioExerciseMediaItem');
    final media = _nullableResolvedMedia(
      payload,
      'media',
      'StudioExerciseMediaItem',
    );
    final assetState = _requiredResponseString(
      payload,
      _responseHasField(payload, 'asset_state') ? 'asset_state' : 'state',
      'StudioExerciseMediaItem',
    ).trim().toLowerCase();
    final resolvedUrl = media?.resolvedUrl?.trim();
    final mediaState = media?.state.trim().toLowerCase();
    final hasReadyResolvedMedia =
        assetState == 'ready' &&
        mediaState == 'ready' &&
        resolvedUrl != null &&
        resolvedUrl.isNotEmpty;
    return StudioExerciseMediaItem(
      exerciseMediaId: _requiredResponseString(
        payload,
        'exercise_media_id',
        'StudioExerciseMediaItem',
      ),
      exerciseId: _requiredResponseString(
        payload,
        'exercise_id',
        'StudioExerciseMediaItem',
      ),
      position: _requiredResponseInt(
        payload,
        'position',
        'StudioExerciseMediaItem',
      ),
      mediaType: _requiredResponseString(
        payload,
        'media_type',
        'StudioExerciseMediaItem',
      ),
      state: assetState,
      previewReady: _responseHasField(payload, 'preview_ready')
          ? _requiredResponseBool(
              payload,
              'preview_ready',
              'StudioExerciseMediaItem',
            )
          : hasReadyResolvedMedia,
      mediaAssetId: _responseHasField(payload, 'media_asset_id')
          ? _nullableResponseString(
              payload,
              'media_asset_id',
              'StudioExerciseMediaItem',
            )
          : null,
      media: hasReadyResolvedMedia ? media : null,
      originalName: _responseHasField(payload, 'original_name')
          ? _nullableResponseString(
              payload,
              'original_name',
              'StudioExerciseMediaItem',
            )
          : null,
      pipelineStage: _optionalNormalizedResponseString(
        payload,
        'pipeline_stage',
        'StudioExerciseMediaItem',
      ),
    );
  }

  StudioExerciseMediaItem copyWith({
    String? exerciseMediaId,
    String? exerciseId,
    int? position,
    String? mediaType,
    String? state,
    bool? previewReady,
    String? mediaAssetId,
    ResolvedMediaData? media,
    String? originalName,
    String? pipelineStage,
    bool clearMediaAssetId = false,
    bool clearMedia = false,
    bool clearOriginalName = false,
    bool clearPipelineStage = false,
  }) {
    return StudioExerciseMediaItem(
      exerciseMediaId: exerciseMediaId ?? this.exerciseMediaId,
      exerciseId: exerciseId ?? this.exerciseId,
      position: position ?? this.position,
      mediaType: mediaType ?? this.mediaType,
      state: state ?? this.state,
      previewReady: previewReady ?? this.previewReady,
      mediaAssetId: clearMediaAssetId
          ? null
          : (mediaAssetId ?? this.mediaAssetId),
      media: clearMedia ? null : (media ?? this.media),
      originalName: clearOriginalName
          ? null
          : (originalName ?? this.originalName),
      pipelineStage: clearPipelineStage
          ? null
          : (pipelineStage ?? this.pipelineStage),
    );
  }
}

@immutable
class StudioExerciseContentRead {
  StudioExerciseContentRead({
    required this.exerciseId,
    required this.contentDocument,
    required List<StudioExerciseMediaItem> media,
    required String etag,
  }) : media = List<StudioExerciseMediaItem>.unmodifiable(media),
       etag = _requireTransportEtag(etag, 'StudioExerciseContentRead');

  final String exerciseId;
  final LessonDocument contentDocument;
  final List<StudioExerciseMediaItem> media;
  final String etag;

  factory StudioExerciseContentRead.fromResponse(
    Object? payload, {
    required String etag,
  }) {
    final media = _requiredResponseList(
      payload,
      'media',
      'StudioExerciseContentRead',
    ).map(StudioExerciseMediaItem.fromResponse).toList(growable: false);
    final mediaTypesByExerciseMediaId = <String, String>{
      for (final item in media) item.exerciseMediaId: item.mediaType,
    };
    return StudioExerciseContentRead(
      exerciseId: _requiredResponseString(
        payload,
        'exercise_id',
        'StudioExerciseContentRead',
      ),
      contentDocument:
          LessonDocument.fromJson(
            _requireResponseField(
              payload,
              'content_document',
              'StudioExerciseContentRead',
            ),
          ).validate(
            mediaTypesByExerciseMediaId: mediaTypesByExerciseMediaId,
            target: LessonDocumentMediaTarget.exercise,
          ),
      media: media,
      etag: etag,
    );
  }
}

@immutable
class StudioExerciseContentWriteResult {
  const StudioExerciseContentWriteResult({
    required this.exerciseId,
    required this.contentDocument,
    required this.etag,
  });

  final String exerciseId;
  final LessonDocument contentDocument;
  final String etag;

  factory StudioExerciseContentWriteResult.fromResponse(
    Object? payload, {
    required String etag,
  }) {
    return StudioExerciseContentWriteResult(
      exerciseId: _requiredResponseString(
        payload,
        'exercise_id',
        'StudioExerciseContentWriteResult',
      ),
      contentDocument: LessonDocument.fromJson(
        _requireResponseField(
          payload,
          'content_document',
          'StudioExerciseContentWriteResult',
        ),
      ),
      etag: _requireTransportEtag(etag, 'StudioExerciseContentWriteResult'),
    );
  }
}

@immutable
class StudioLessonContentRead {
  StudioLessonContentRead({
    required this.lessonId,
    required this.contentDocument,
    required List<StudioLessonContentMediaItem> media,
    required String etag,
  }) : media = List<StudioLessonContentMediaItem>.unmodifiable(media),
       etag = _requireTransportEtag(etag, 'StudioLessonContentRead');

  final String lessonId;
  final LessonDocument contentDocument;
  final List<StudioLessonContentMediaItem> media;
  final String etag;

  factory StudioLessonContentRead.fromResponse(
    Object? payload, {
    required String etag,
  }) {
    final media = _requiredResponseList(
      payload,
      'media',
      'StudioLessonContentRead',
    ).map(StudioLessonContentMediaItem.fromResponse).toList(growable: false);
    final mediaTypesByLessonMediaId = <String, String>{
      for (final item in media) item.lessonMediaId: item.mediaType,
    };
    return StudioLessonContentRead(
      lessonId: _requiredResponseString(
        payload,
        'lesson_id',
        'StudioLessonContentRead',
      ),
      contentDocument:
          LessonDocument.fromJson(
            _requireResponseField(
              payload,
              'content_document',
              'StudioLessonContentRead',
            ),
          ).validate(
            mediaTypesByLessonMediaId: mediaTypesByLessonMediaId,
            target: LessonDocumentMediaTarget.lesson,
          ),
      media: media,
      etag: etag,
    );
  }
}

@immutable
class StudioLessonContentWriteResult {
  const StudioLessonContentWriteResult({
    required this.lessonId,
    required this.contentDocument,
    required this.etag,
  });

  final String lessonId;
  final LessonDocument contentDocument;
  final String etag;

  factory StudioLessonContentWriteResult.fromResponse(
    Object? payload, {
    required String etag,
  }) {
    return StudioLessonContentWriteResult(
      lessonId: _requiredResponseString(
        payload,
        'lesson_id',
        'StudioLessonContentWriteResult',
      ),
      contentDocument: LessonDocument.fromJson(
        _requireResponseField(
          payload,
          'content_document',
          'StudioLessonContentWriteResult',
        ),
      ),
      etag: _requireTransportEtag(etag, 'StudioLessonContentWriteResult'),
    );
  }
}

String _requireTransportEtag(String value, String label) {
  final normalized = value.trim();
  if (normalized.isEmpty) {
    throw StateError('$label requires a non-empty ETag transport token');
  }
  return normalized;
}

@immutable
class StudioLessonMediaItem {
  const StudioLessonMediaItem({
    required this.lessonMediaId,
    required this.lessonId,
    required this.position,
    required this.mediaType,
    required this.state,
    required this.previewReady,
    this.mediaAssetId,
    this.media,
    this.originalName,
    this.pipelineStage,
    this.displayOrientation,
  });

  final String lessonMediaId;
  final String lessonId;
  final int position;
  final String mediaType;
  final String state;
  final bool previewReady;
  final String? mediaAssetId;
  final ResolvedMediaData? media;
  final String? originalName;
  final String? pipelineStage;
  final LessonVideoDisplayOrientation? displayOrientation;

  String get assetState => state.trim().toLowerCase();

  bool get hasReadyResolvedMedia {
    final resolvedUrl = media?.resolvedUrl?.trim();
    final mediaState = media?.state.trim().toLowerCase();
    return assetState == 'ready' &&
        media != null &&
        mediaState == 'ready' &&
        resolvedUrl != null &&
        resolvedUrl.isNotEmpty;
  }

  bool get isPendingPipelineState =>
      assetState == 'uploaded' || assetState == 'processing';

  bool get isFailedPipelineState => assetState == 'failed';

  factory StudioLessonMediaItem.fromResponse(Object? payload) {
    final media = _nullableResolvedMedia(
      payload,
      'media',
      'StudioLessonMediaItem',
    );
    final assetState = _requiredResponseString(
      payload,
      'state',
      'StudioLessonMediaItem',
    ).trim().toLowerCase();
    final resolvedUrl = media?.resolvedUrl?.trim();
    final mediaState = media?.state.trim().toLowerCase();
    final hasReadyResolvedMedia =
        assetState == 'ready' &&
        mediaState == 'ready' &&
        resolvedUrl != null &&
        resolvedUrl.isNotEmpty;
    final mediaType = _requiredResponseString(
      payload,
      'media_type',
      'StudioLessonMediaItem',
    );
    return StudioLessonMediaItem(
      lessonMediaId: _requiredResponseString(
        payload,
        'lesson_media_id',
        'StudioLessonMediaItem',
      ),
      lessonId: _requiredResponseString(
        payload,
        'lesson_id',
        'StudioLessonMediaItem',
      ),
      position: _requiredResponseInt(
        payload,
        'position',
        'StudioLessonMediaItem',
      ),
      mediaType: mediaType,
      state: assetState,
      previewReady: hasReadyResolvedMedia,
      mediaAssetId: _nullableResponseString(
        payload,
        'media_asset_id',
        'StudioLessonMediaItem',
      ),
      media: hasReadyResolvedMedia ? media : null,
      pipelineStage: _optionalNormalizedResponseString(
        payload,
        'pipeline_stage',
        'StudioLessonMediaItem',
      ),
      displayOrientation: LessonVideoDisplayOrientation.fromPlacementPayload(
        payload,
        mediaType: mediaType,
        label: 'StudioLessonMediaItem',
      ),
    );
  }

  factory StudioLessonMediaItem.fromPlacementResponse(Object? payload) {
    final media = _nullableResolvedMedia(
      payload,
      'media',
      'StudioLessonMediaPlacement',
    );
    final assetState = _requiredResponseString(
      payload,
      'asset_state',
      'StudioLessonMediaPlacement',
    ).trim().toLowerCase();
    final resolvedUrl = media?.resolvedUrl?.trim();
    final mediaState = media?.state.trim().toLowerCase();
    final hasReadyResolvedMedia =
        assetState == 'ready' &&
        mediaState == 'ready' &&
        resolvedUrl != null &&
        resolvedUrl.isNotEmpty;
    final mediaType = _requiredResponseString(
      payload,
      'media_type',
      'StudioLessonMediaPlacement',
    );
    return StudioLessonMediaItem(
      lessonMediaId: _requiredResponseString(
        payload,
        'lesson_media_id',
        'StudioLessonMediaPlacement',
      ),
      lessonId: _requiredResponseString(
        payload,
        'lesson_id',
        'StudioLessonMediaPlacement',
      ),
      position: _requiredResponseInt(
        payload,
        'position',
        'StudioLessonMediaPlacement',
      ),
      mediaType: mediaType,
      state: assetState,
      previewReady: hasReadyResolvedMedia,
      mediaAssetId: _nullableResponseString(
        payload,
        'media_asset_id',
        'StudioLessonMediaPlacement',
      ),
      media: hasReadyResolvedMedia ? media : null,
      pipelineStage: _optionalNormalizedResponseString(
        payload,
        'pipeline_stage',
        'StudioLessonMediaPlacement',
      ),
      displayOrientation: LessonVideoDisplayOrientation.fromPlacementPayload(
        payload,
        mediaType: mediaType,
        label: 'StudioLessonMediaPlacement',
      ),
    );
  }

  StudioLessonMediaItem copyWith({
    String? lessonMediaId,
    String? lessonId,
    int? position,
    String? mediaType,
    String? state,
    bool? previewReady,
    String? mediaAssetId,
    ResolvedMediaData? media,
    String? originalName,
    String? pipelineStage,
    LessonVideoDisplayOrientation? displayOrientation,
    bool clearMediaAssetId = false,
    bool clearMedia = false,
    bool clearOriginalName = false,
    bool clearPipelineStage = false,
    bool clearDisplayOrientation = false,
  }) {
    return StudioLessonMediaItem(
      lessonMediaId: lessonMediaId ?? this.lessonMediaId,
      lessonId: lessonId ?? this.lessonId,
      position: position ?? this.position,
      mediaType: mediaType ?? this.mediaType,
      state: state ?? this.state,
      previewReady: previewReady ?? this.previewReady,
      mediaAssetId: clearMediaAssetId
          ? null
          : (mediaAssetId ?? this.mediaAssetId),
      media: clearMedia ? null : (media ?? this.media),
      originalName: clearOriginalName
          ? null
          : (originalName ?? this.originalName),
      pipelineStage: clearPipelineStage
          ? null
          : (pipelineStage ?? this.pipelineStage),
      displayOrientation: clearDisplayOrientation
          ? null
          : (displayOrientation ?? this.displayOrientation),
    );
  }
}

@immutable
class MediaPipelineStatus {
  const MediaPipelineStatus({
    required this.mediaAssetId,
    required this.assetState,
    required this.pipelineStage,
    required this.attempts,
    required this.ledgerPresent,
    required this.observabilitySource,
  });

  final String mediaAssetId;
  final String assetState;
  final String pipelineStage;
  final int attempts;
  final bool ledgerPresent;
  final String observabilitySource;

  factory MediaPipelineStatus.fromResponse(Object? payload) {
    const label = 'MediaPipelineStatus';
    _rejectMediaPipelineLeakFields(payload, label);
    final observability = _requiredResponseMap(payload, 'observability', label);
    _rejectMediaPipelineLeakFields(observability, '$label.observability');
    return MediaPipelineStatus(
      mediaAssetId: _requiredResponseString(payload, 'media_asset_id', label),
      assetState: _requiredResponseString(
        payload,
        'asset_state',
        label,
      ).trim().toLowerCase(),
      pipelineStage: _requiredResponseString(
        payload,
        'pipeline_stage',
        label,
      ).trim().toLowerCase(),
      attempts: _requiredResponseInt(payload, 'attempts', label),
      ledgerPresent: _requiredResponseBool(
        observability,
        'ledger_present',
        '$label.observability',
      ),
      observabilitySource: _requiredResponseString(
        observability,
        'source',
        '$label.observability',
      ),
    );
  }
}

void _rejectMediaPipelineLeakFields(Object? payload, String label) {
  const forbidden = <String>{
    'url',
    'resolved_url',
    'playback_url',
    'signed_url',
    'source_path',
    'storage_path',
    'object_path',
    'bucket',
    'bucket_id',
  };
  if (payload is! Map) {
    throw StateError('$label returned a non-object payload');
  }
  for (final entry in payload.entries) {
    final key = entry.key.toString();
    if (forbidden.contains(key)) {
      throw StateError('$label must not include field "$key"');
    }
    final value = entry.value;
    if (value is Map) {
      _rejectMediaPipelineLeakFields(value, '$label.$key');
    } else if (value is List) {
      for (var index = 0; index < value.length; index += 1) {
        final item = value[index];
        if (item is Map) {
          _rejectMediaPipelineLeakFields(item, '$label.$key[$index]');
        }
      }
    }
  }
}

@immutable
class StudioLessonMediaUploadTarget {
  const StudioLessonMediaUploadTarget({
    required this.mediaAssetId,
    required this.assetState,
    required this.uploadSessionId,
    required this.uploadEndpoint,
    required this.uploadMethod,
    required this.uploadHeaders,
    required this.expiresAt,
    required this.completionEndpoint,
  });

  final String mediaAssetId;
  final String assetState;
  final String uploadSessionId;
  final String uploadEndpoint;
  final String uploadMethod;
  final Map<String, String> uploadHeaders;
  final DateTime expiresAt;
  final String completionEndpoint;

  bool get isDirectUploadEndpoint {
    final uri = Uri.tryParse(uploadEndpoint);
    return uri != null && uri.hasScheme;
  }

  factory StudioLessonMediaUploadTarget.fromResponse(Object? payload) {
    final mediaAssetId = _requiredResponseString(
      payload,
      'media_asset_id',
      'StudioLessonMediaUploadTarget',
    );
    return StudioLessonMediaUploadTarget(
      mediaAssetId: mediaAssetId,
      assetState: _requiredResponseString(
        payload,
        'asset_state',
        'StudioLessonMediaUploadTarget',
      ),
      uploadSessionId: _requiredResponseString(
        payload,
        'upload_session_id',
        'StudioLessonMediaUploadTarget',
      ),
      uploadEndpoint: _requiredResponseString(
        payload,
        'upload_endpoint',
        'StudioLessonMediaUploadTarget',
      ),
      uploadMethod: _responseHasField(payload, 'upload_method')
          ? _requiredResponseString(
              payload,
              'upload_method',
              'StudioLessonMediaUploadTarget',
            )
          : 'PUT',
      uploadHeaders: _optionalResponseStringMap(
        payload,
        'upload_headers',
        'StudioLessonMediaUploadTarget',
      ),
      expiresAt: _requiredResponseUtcDateTime(
        payload,
        'expires_at',
        'StudioLessonMediaUploadTarget',
      ),
      completionEndpoint: _responseHasField(payload, 'completion_endpoint')
          ? _requiredResponseString(
              payload,
              'completion_endpoint',
              'StudioLessonMediaUploadTarget',
            )
          : '/api/media-assets/$mediaAssetId/upload-completion',
    );
  }
}

@immutable
class StudioLessonMediaPreviewItem {
  const StudioLessonMediaPreviewItem({
    required this.lessonMediaId,
    required this.mediaType,
    required this.assetState,
    required this.authoritativeEditorReady,
    this.previewUrl,
    this.durationSeconds,
    this.fileName,
    this.failureReason,
    this.pipelineStage,
  });

  final String lessonMediaId;
  final String mediaType;
  final String assetState;
  final bool authoritativeEditorReady;
  final String? previewUrl;
  final int? durationSeconds;
  final String? fileName;
  final String? failureReason;
  final String? pipelineStage;

  factory StudioLessonMediaPreviewItem.fromResponse(
    String lessonMediaId,
    Object? payload,
  ) {
    return StudioLessonMediaPreviewItem.fromPlacementResponse(
      lessonMediaId,
      payload,
    );
  }

  factory StudioLessonMediaPreviewItem.fromLessonMediaItem(
    StudioLessonMediaItem item,
  ) {
    final resolvedUrl = item.media?.resolvedUrl?.trim();
    final isReady = item.hasReadyResolvedMedia;
    return StudioLessonMediaPreviewItem(
      lessonMediaId: item.lessonMediaId,
      mediaType: item.mediaType,
      assetState: item.assetState,
      authoritativeEditorReady: isReady,
      previewUrl: isReady ? resolvedUrl : null,
      failureReason: item.assetState == 'failed' ? 'failed' : null,
      pipelineStage: item.pipelineStage,
    );
  }

  factory StudioLessonMediaPreviewItem.fromPlacementResponse(
    String lessonMediaId,
    Object? payload,
  ) {
    final media = _nullableResolvedMedia(
      payload,
      'media',
      'StudioLessonMediaPreviewItem',
    );
    final resolvedUrl = media?.resolvedUrl?.trim();
    final mediaState = media?.state.trim().toLowerCase();
    final assetState = _requiredResponseString(
      payload,
      'asset_state',
      'StudioLessonMediaPreviewItem',
    ).trim().toLowerCase();
    final isReady =
        assetState == 'ready' &&
        mediaState == 'ready' &&
        resolvedUrl != null &&
        resolvedUrl.isNotEmpty;
    return StudioLessonMediaPreviewItem(
      lessonMediaId: lessonMediaId,
      mediaType: _requiredResponseString(
        payload,
        'media_type',
        'StudioLessonMediaPreviewItem',
      ),
      assetState: assetState,
      authoritativeEditorReady: isReady,
      previewUrl: isReady ? resolvedUrl : null,
      failureReason: assetState == 'failed' ? 'failed' : null,
      pipelineStage: _optionalNormalizedResponseString(
        payload,
        'pipeline_stage',
        'StudioLessonMediaPreviewItem',
      ),
    );
  }
}

@immutable
class StudioLessonMediaPreviewBatch {
  StudioLessonMediaPreviewBatch({
    required List<StudioLessonMediaPreviewItem> items,
  }) : items = List<StudioLessonMediaPreviewItem>.unmodifiable(items);

  final List<StudioLessonMediaPreviewItem> items;

  bool get isEmpty => items.isEmpty;

  StudioLessonMediaPreviewItem? itemFor(String lessonMediaId) {
    for (final item in items) {
      if (item.lessonMediaId == lessonMediaId) {
        return item;
      }
    }
    return null;
  }
}

@immutable
@immutable
class SpecialOfferVideoData {
  const SpecialOfferVideoData({
    required this.mediaId,
    required this.state,
    required this.resolvedUrl,
  });

  final String mediaId;
  final String state;
  final String resolvedUrl;

  factory SpecialOfferVideoData.fromResponse(
    Object? payload, {
    String label = 'SpecialOfferVideo',
  }) {
    return SpecialOfferVideoData(
      mediaId: _requiredResponseString(payload, 'media_id', label),
      state: _requiredResponseString(payload, 'state', label),
      resolvedUrl: _requiredResponseString(payload, 'resolved_url', label),
    );
  }

  static SpecialOfferVideoData? fromNullableResponse(
    Object? payload,
    String field,
    String label,
  ) {
    final value = _responseHasField(payload, field)
        ? _requireResponseField(payload, field, label)
        : null;
    return switch (value) {
      null => null,
      final Map data => SpecialOfferVideoData.fromResponse(
        Map<String, Object?>.from(data),
        label: '$label.$field',
      ),
      final Object _ => throw StateError(
        '$label field "$field" must be an object or null',
      ),
    };
  }
}

@immutable
class SpecialOfferVideoStatus {
  const SpecialOfferVideoStatus({
    required this.state,
    required this.video,
    required this.blockedReason,
    required this.failureReason,
  });

  static const Set<String> terminalStates = {
    'ready',
    'failed',
    'rejected',
    'none',
  };

  final String state;
  final SpecialOfferVideoData? video;
  final String? blockedReason;
  final String? failureReason;

  bool get isTerminal => terminalStates.contains(state);

  factory SpecialOfferVideoStatus.fromResponse(
    Object? payload, {
    String label = 'SpecialOfferVideoStatus',
  }) {
    return SpecialOfferVideoStatus(
      state: _requiredResponseString(payload, 'state', label),
      video: SpecialOfferVideoData.fromNullableResponse(
        payload,
        'video',
        label,
      ),
      blockedReason: _optionalNullableResponseString(
        payload,
        'blocked_reason',
        label,
      ),
      failureReason: _optionalNullableResponseString(
        payload,
        'failure_reason',
        label,
      ),
    );
  }
}

class SpecialOfferImageData {
  const SpecialOfferImageData({
    this.mediaId,
    required this.state,
    this.resolvedUrl,
    this.compositorVersion,
    this.outputWidth,
    this.outputHeight,
    this.aspectRatio,
  });

  final String? mediaId;
  final String state;
  final String? resolvedUrl;
  final String? compositorVersion;
  final int? outputWidth;
  final int? outputHeight;
  final double? aspectRatio;

  factory SpecialOfferImageData.fromResponse(
    Object? payload, {
    String label = 'SpecialOfferImage',
  }) {
    return SpecialOfferImageData(
      mediaId: _optionalNullableResponseString(payload, 'media_id', label),
      state: _requiredResponseString(payload, 'state', label),
      resolvedUrl: _optionalNullableResponseString(
        payload,
        'resolved_url',
        label,
      ),
      compositorVersion: _optionalNullableResponseString(
        payload,
        'compositor_version',
        label,
      ),
      outputWidth: _optionalNullableResponseInt(payload, 'output_width', label),
      outputHeight: _optionalNullableResponseInt(
        payload,
        'output_height',
        label,
      ),
      aspectRatio: _optionalNullableResponseDouble(
        payload,
        'aspect_ratio',
        label,
      ),
    );
  }
}

@immutable
class SpecialOfferPackageDescriptionCurrent {
  SpecialOfferPackageDescriptionCurrent({
    required this.packageDescription,
    required Map<String, Object?> lineage,
  }) : lineage = Map<String, Object?>.unmodifiable(lineage);

  final String packageDescription;
  final Map<String, Object?> lineage;

  factory SpecialOfferPackageDescriptionCurrent.fromResponse(
    Object? payload, {
    String label = 'SpecialOfferPackageDescriptionCurrent',
  }) {
    return SpecialOfferPackageDescriptionCurrent(
      packageDescription: _requiredResponseString(
        payload,
        'package_description',
        label,
      ),
      lineage: _requiredResponseMap(payload, 'lineage', label),
    );
  }
}

enum SpecialOfferUploadOutcome {
  applied,
  sourceSelected,
  storageFailed,
  moderationRejected,
  moderationFailed,
  bindingFailed,
  unconfirmed;

  static SpecialOfferUploadOutcome fromResponse(
    Object? payload, {
    required String offerId,
    required bool successfulResponse,
  }) {
    if (payload is! Map) return unconfirmed;
    final receipt = payload['upload_receipt'];
    if (receipt is! Map || receipt['special_offer_id'] != offerId) {
      return unconfirmed;
    }
    final generationId = receipt['generation_id'];
    if (generationId is! String || generationId.trim().isEmpty) {
      return unconfirmed;
    }
    if (!successfulResponse) {
      return switch (receipt['outcome']) {
        'source_selected' => sourceSelected,
        'storage_failed' => storageFailed,
        'moderation_rejected' => moderationRejected,
        'moderation_failed' => moderationFailed,
        'binding_failed' => bindingFailed,
        _ => unconfirmed,
      };
    }

    final image = payload['image'];
    final outputId = receipt['output_id'];
    final mediaId = receipt['media_asset_id'];
    final url = image is Map ? image['resolved_url'] : null;
    if (receipt['outcome'] == 'applied' &&
        payload['special_offer_id'] == offerId &&
        payload['active_source_art_generation_id'] == generationId &&
        payload['active_output_source_art_generation_id'] == generationId &&
        payload['usable_image'] == true &&
        payload['usable_image_source_kind'] == 'teacher_upload' &&
        payload['image_current'] == true &&
        payload['composite_current'] == true &&
        outputId is String &&
        outputId.isNotEmpty &&
        outputId == payload['active_output_id'] &&
        mediaId is String &&
        mediaId.isNotEmpty &&
        mediaId == payload['active_media_asset_id'] &&
        image is Map &&
        image['media_id'] == mediaId &&
        image['source_art_generation_id'] == generationId &&
        image['state'] == 'ready' &&
        url is String &&
        url.trim().isNotEmpty) {
      return applied;
    }
    return unconfirmed;
  }
}

@immutable
class SpecialOfferExecutionState {
  SpecialOfferExecutionState({
    this.educationFacts,
    required this.specialOfferId,
    required this.activeOutputId,
    required this.activeMediaAssetId,
    required this.activeCompositorVersion,
    required this.activeOutputWidth,
    required this.activeOutputHeight,
    required this.activeOutputAspectRatio,
    required this.stateHash,
    required this.productTitle,
    required this.productDescription,
    required this.productTagline,
    required this.attemptId,
    required this.status,
    required this.textId,
    required this.sourceCount,
    required this.overwriteApplied,
    required this.imageCurrent,
    required this.imageRequired,
    required this.priceAmountCents,
    required this.priceCurrency,
    required this.formattedPrice,
    required this.sellable,
    required this.lifecycleStatus,
    required this.checkoutReady,
    required this.activationReady,
    required this.activationBlockedReason,
    required this.prepared,
    required this.preparedAt,
    required this.commerceStatus,
    required this.blockedReason,
    required this.productTitleReady,
    required this.productDescriptionReady,
    required this.productSurfaceReadyForPrepare,
    required this.productSurfaceReadyForDiscovery,
    required List<String> courseIds,
    required this.image,
    this.video,
    required this.letterImageUrl,
    required this.packageDescriptionCurrent,
    this.usableImage = false,
    this.usableImageSourceKind,
    this.imageFailureReason,
    this.usablePackageDescription = false,
    this.packageDescriptionSourceKind,
    this.packageFailureReason,
    this.generationContextStale = false,
    this.compositeCurrent = false,
    this.compositeBlocker,
    this.commerceMappingCurrent = false,
    this.campaignReady = false,
    bool? campaignEligible,
    this.campaignEligibilityBlocker,
    this.campaignEligibilityReason,
    List<String> blockerCodes = const [],
    List<String> advisoryCodes = const [],
    this.primaryBlocker,
  }) : campaignEligible = campaignEligible ?? campaignReady,
       courseIds = List<String>.unmodifiable(courseIds),
       blockerCodes = List<String>.unmodifiable(blockerCodes),
       advisoryCodes = List<String>.unmodifiable(advisoryCodes);

  final String specialOfferId;
  final EducationOfferFacts? educationFacts;
  final String? activeOutputId;
  final String? activeMediaAssetId;
  final String? activeCompositorVersion;
  final int? activeOutputWidth;
  final int? activeOutputHeight;
  final double? activeOutputAspectRatio;
  final String stateHash;
  final String? productTitle;
  final String? productDescription;
  final String? productTagline;
  final String? attemptId;
  final String? status;
  final String? textId;
  final int sourceCount;
  final bool overwriteApplied;
  final bool imageCurrent;
  final bool imageRequired;
  final int priceAmountCents;
  final String priceCurrency;
  final String formattedPrice;
  final bool sellable;
  final String lifecycleStatus;
  final bool checkoutReady;
  final bool activationReady;
  final String? activationBlockedReason;
  final bool prepared;
  final DateTime? preparedAt;
  final String? commerceStatus;
  final String? blockedReason;
  final bool productTitleReady;
  final bool productDescriptionReady;
  final bool productSurfaceReadyForPrepare;
  final bool productSurfaceReadyForDiscovery;
  final List<String> courseIds;
  final SpecialOfferImageData? image;

  final String? letterImageUrl;

  final SpecialOfferVideoData? video;
  final SpecialOfferPackageDescriptionCurrent? packageDescriptionCurrent;
  final bool usableImage;
  final String? usableImageSourceKind;
  final String? imageFailureReason;
  final bool usablePackageDescription;
  final String? packageDescriptionSourceKind;
  final String? packageFailureReason;
  final bool generationContextStale;
  final bool compositeCurrent;
  final String? compositeBlocker;
  final bool commerceMappingCurrent;
  final bool campaignReady;
  final bool campaignEligible;
  final String? campaignEligibilityBlocker;
  final String? campaignEligibilityReason;
  final List<String> blockerCodes;
  final List<String> advisoryCodes;
  final String? primaryBlocker;

  bool get hasRenderableImage {
    final resolvedUrl = image?.resolvedUrl?.trim();
    return image?.state == 'ready' &&
        resolvedUrl != null &&
        resolvedUrl.isNotEmpty;
  }

  double? get backendImageAspectRatio =>
      image?.aspectRatio ?? activeOutputAspectRatio;

  bool get canRegenerateImage =>
      lifecycleStatus != 'archived' && activeOutputId != null;

  factory SpecialOfferExecutionState.fromResponse(
    Object? payload, {
    String label = 'SpecialOfferExecutionState',
  }) {
    _rejectResponseFields(payload, const <String>{
      'stripe_product_id',
      'active_stripe_price_id',
    }, label);
    final imageValue = _requireResponseField(payload, 'image', label);
    return SpecialOfferExecutionState(
      educationFacts: EducationOfferFacts.maybeFromResponse(payload),
      specialOfferId: _requiredResponseString(
        payload,
        'special_offer_id',
        label,
      ),
      activeOutputId: _nullableResponseString(
        payload,
        'active_output_id',
        label,
      ),
      activeMediaAssetId: _nullableResponseString(
        payload,
        'active_media_asset_id',
        label,
      ),
      activeCompositorVersion: _optionalNullableResponseString(
        payload,
        'active_compositor_version',
        label,
      ),
      activeOutputWidth: _optionalNullableResponseInt(
        payload,
        'active_output_width',
        label,
      ),
      activeOutputHeight: _optionalNullableResponseInt(
        payload,
        'active_output_height',
        label,
      ),
      activeOutputAspectRatio: _optionalNullableResponseDouble(
        payload,
        'active_output_aspect_ratio',
        label,
      ),
      stateHash: _requiredResponseString(payload, 'state_hash', label),
      productTitle: _nullableResponseString(payload, 'product_title', label),
      productDescription: _nullableResponseString(
        payload,
        'product_description',
        label,
      ),
      productTagline: _nullableResponseString(
        payload,
        'product_tagline',
        label,
      ),
      attemptId: _nullableResponseString(payload, 'attempt_id', label),
      status: _nullableResponseString(payload, 'status', label),
      textId: _nullableResponseString(payload, 'text_id', label),
      sourceCount: _requiredResponseInt(payload, 'source_count', label),
      overwriteApplied: _requiredResponseBool(
        payload,
        'overwrite_applied',
        label,
      ),
      imageCurrent: _requiredResponseBool(payload, 'image_current', label),
      imageRequired: _requiredResponseBool(payload, 'image_required', label),
      priceAmountCents: _requiredResponseInt(
        payload,
        'price_amount_cents',
        label,
      ),
      priceCurrency: _requiredResponseString(payload, 'price_currency', label),
      formattedPrice: _requiredResponseString(
        payload,
        'formatted_price',
        label,
      ),
      sellable: _requiredResponseBool(payload, 'sellable', label),
      lifecycleStatus: _requiredResponseString(
        payload,
        'lifecycle_status',
        label,
      ).trim().toLowerCase(),
      checkoutReady: _requiredResponseBool(payload, 'checkout_ready', label),
      activationReady: _optionalResponseBool(
        payload,
        'activation_ready',
        label,
      ),
      activationBlockedReason: _optionalNullableResponseString(
        payload,
        'activation_blocked_reason',
        label,
      ),
      prepared: _requiredResponseBool(payload, 'prepared', label),
      preparedAt: _nullableResponseUtcDateTime(payload, 'prepared_at', label),
      commerceStatus: _nullableResponseString(
        payload,
        'commerce_status',
        label,
      ),
      blockedReason: _nullableResponseString(payload, 'blocked_reason', label),
      productTitleReady: _requiredResponseBool(
        payload,
        'product_title_ready',
        label,
      ),
      productDescriptionReady: _requiredResponseBool(
        payload,
        'product_description_ready',
        label,
      ),
      productSurfaceReadyForPrepare: _requiredResponseBool(
        payload,
        'product_surface_ready_for_prepare',
        label,
      ),
      productSurfaceReadyForDiscovery: _requiredResponseBool(
        payload,
        'product_surface_ready_for_discovery',
        label,
      ),
      courseIds: _requiredResponseStringList(payload, 'course_ids', label),
      letterImageUrl: _optionalNullableResponseString(
        payload,
        'letter_image_url',
        label,
      ),
      video: SpecialOfferVideoData.fromNullableResponse(
        payload,
        'video',
        label,
      ),
      image: switch (imageValue) {
        null => null,
        final Map<String, dynamic> data => SpecialOfferImageData.fromResponse(
          data,
          label: '$label.image',
        ),
        final Map data => SpecialOfferImageData.fromResponse(
          Map<String, Object?>.from(data),
          label: '$label.image',
        ),
        final Object _ => throw StateError(
          '$label field "image" must be an object or null',
        ),
      },
      packageDescriptionCurrent: switch (_nullableResponseMap(
        payload,
        'package_description_current',
        label,
      )) {
        null => null,
        final Map<String, Object?> data =>
          SpecialOfferPackageDescriptionCurrent.fromResponse(
            data,
            label: '$label.package_description_current',
          ),
      },
      usableImage: _responseHasField(payload, 'usable_image')
          ? _optionalResponseBool(payload, 'usable_image', label)
          : imageValue != null,
      usableImageSourceKind: _optionalNullableResponseString(
        payload,
        'usable_image_source_kind',
        label,
      ),
      imageFailureReason: _optionalNullableResponseString(
        payload,
        'image_failure_reason',
        label,
      ),
      usablePackageDescription:
          _responseHasField(payload, 'usable_package_description')
          ? _optionalResponseBool(payload, 'usable_package_description', label)
          : _nullableResponseMap(
                  payload,
                  'package_description_current',
                  label,
                ) !=
                null,
      packageDescriptionSourceKind: _optionalNullableResponseString(
        payload,
        'package_description_source_kind',
        label,
      ),
      packageFailureReason: _optionalNullableResponseString(
        payload,
        'package_failure_reason',
        label,
      ),
      generationContextStale: _optionalResponseBool(
        payload,
        'generation_context_stale',
        label,
      ),
      compositeCurrent: _responseHasField(payload, 'composite_current')
          ? _optionalResponseBool(payload, 'composite_current', label)
          : _requiredResponseBool(payload, 'image_current', label),
      compositeBlocker: _optionalNullableResponseString(
        payload,
        'composite_blocker',
        label,
      ),
      commerceMappingCurrent:
          _responseHasField(payload, 'commerce_mapping_current')
          ? _optionalResponseBool(payload, 'commerce_mapping_current', label)
          : _requiredResponseBool(payload, 'prepared', label),
      campaignReady: _responseHasField(payload, 'campaign_ready')
          ? _optionalResponseBool(payload, 'campaign_ready', label)
          : _requiredResponseBool(payload, 'checkout_ready', label),
      campaignEligible: _responseHasField(payload, 'campaign_eligible')
          ? _optionalResponseBool(payload, 'campaign_eligible', label)
          : (_responseHasField(payload, 'campaign_ready')
                ? _optionalResponseBool(payload, 'campaign_ready', label)
                : _requiredResponseBool(payload, 'checkout_ready', label)),
      campaignEligibilityBlocker: _optionalNullableResponseString(
        payload,
        'campaign_eligibility_blocker',
        label,
      ),
      campaignEligibilityReason: _optionalNullableResponseString(
        payload,
        'campaign_eligibility_reason',
        label,
      ),
      blockerCodes: _optionalResponseStringList(
        payload,
        'blocker_codes',
        label,
      ),
      advisoryCodes: _optionalResponseStringList(
        payload,
        'advisory_codes',
        label,
      ),
      primaryBlocker: _optionalNullableResponseString(
        payload,
        'primary_blocker',
        label,
      ),
    );
  }
}

@immutable
class SpecialOfferShareLink {
  const SpecialOfferShareLink({
    required this.specialOfferId,
    required this.shareUrl,
    required this.expiresAt,
  });

  final String specialOfferId;
  final String shareUrl;
  final DateTime expiresAt;

  factory SpecialOfferShareLink.fromResponse(
    Object? payload, {
    String label = 'SpecialOfferShareLink',
  }) {
    return SpecialOfferShareLink(
      specialOfferId: _requiredResponseString(
        payload,
        'special_offer_id',
        label,
      ),
      shareUrl: _requiredResponseString(payload, 'share_url', label),
      expiresAt: _requiredResponseUtcDateTime(payload, 'expires_at', label),
    );
  }
}

@immutable
class TeacherActiveOfferLink {
  const TeacherActiveOfferLink({
    required this.specialOfferId,
    required this.title,
    required this.statusText,
    this.offerUrl,
    this.formattedPrice,
  });

  final String specialOfferId;
  final String title;
  final String statusText;
  final String? offerUrl;
  final String? formattedPrice;

  bool get isVerified => offerUrl != null;

  factory TeacherActiveOfferLink.fromResponse(
    Object? payload, {
    String label = 'TeacherActiveOfferLink',
  }) {
    final verified =
        _requiredResponseString(payload, 'status', label) == 'verified';
    return TeacherActiveOfferLink(
      specialOfferId: _requiredResponseString(
        payload,
        'special_offer_id',
        label,
      ),
      title: _requiredResponseString(payload, 'title', label),
      statusText: _requiredResponseString(payload, 'status_text', label),
      offerUrl: verified
          ? _requiredResponseString(payload, 'offer_url', label)
          : null,
      formattedPrice: _optionalNullableResponseString(
        payload,
        'formatted_price',
        label,
      ),
    );
  }
}

@immutable
class TeacherActiveOfferLinks {
  const TeacherActiveOfferLinks({required this.checkedAt, required this.items});

  final DateTime checkedAt;
  final List<TeacherActiveOfferLink> items;

  factory TeacherActiveOfferLinks.fromResponse(
    Object? payload, {
    String label = 'TeacherActiveOfferLinks',
  }) {
    return TeacherActiveOfferLinks(
      checkedAt: _requiredResponseUtcDateTime(payload, 'checked_at', label),
      items: _requiredResponseList(payload, 'items', label)
          .map(
            (item) =>
                TeacherActiveOfferLink.fromResponse(item, label: '$label.item'),
          )
          .toList(growable: false),
    );
  }
}

@immutable
class DirectAccessGrantRequest {
  const DirectAccessGrantRequest({
    required this.clientRequestId,
    required this.email,
    required this.courseIds,
    required this.courseFamilyIds,
    required this.membershipDurationDays,
    required this.reason,
    required this.note,
  });

  final String clientRequestId;
  final String email;
  final List<String> courseIds;
  final List<String> courseFamilyIds;
  final int? membershipDurationDays;
  final String reason;
  final String? note;

  Map<String, Object?> toJson() {
    return <String, Object?>{
      'client_request_id': clientRequestId,
      'email': email,
      'course_ids': courseIds,
      'course_family_ids': courseFamilyIds,
      'membership_duration_days': membershipDurationDays,
      'reason': reason,
      'note': note,
    };
  }
}

@immutable
class DirectAccessGrantMembershipResult {
  const DirectAccessGrantMembershipResult({
    required this.status,
    required this.membershipId,
    required this.source,
    required this.expiresAt,
  });

  final String status;
  final String? membershipId;
  final String? source;
  final DateTime? expiresAt;

  factory DirectAccessGrantMembershipResult.fromResponse(
    Object? payload, {
    String label = 'DirectAccessGrantMembershipResult',
  }) {
    return DirectAccessGrantMembershipResult(
      status: _requiredResponseString(payload, 'status', label),
      membershipId: _nullableResponseString(payload, 'membership_id', label),
      source: _nullableResponseString(payload, 'source', label),
      expiresAt: _nullableResponseUtcDateTime(payload, 'expires_at', label),
    );
  }
}

@immutable
class DirectAccessGrantCreatedEnrollment {
  const DirectAccessGrantCreatedEnrollment({
    required this.courseId,
    required this.enrollmentId,
  });

  final String courseId;
  final String enrollmentId;

  factory DirectAccessGrantCreatedEnrollment.fromResponse(
    Object? payload, {
    String label = 'DirectAccessGrantCreatedEnrollment',
  }) {
    return DirectAccessGrantCreatedEnrollment(
      courseId: _requiredResponseString(payload, 'course_id', label),
      enrollmentId: _requiredResponseString(payload, 'enrollment_id', label),
    );
  }
}

@immutable
class DirectAccessGrantExistingEnrollment {
  const DirectAccessGrantExistingEnrollment({
    required this.courseId,
    required this.enrollmentId,
    required this.source,
  });

  final String courseId;
  final String enrollmentId;
  final String source;

  factory DirectAccessGrantExistingEnrollment.fromResponse(
    Object? payload, {
    String label = 'DirectAccessGrantExistingEnrollment',
  }) {
    return DirectAccessGrantExistingEnrollment(
      courseId: _requiredResponseString(payload, 'course_id', label),
      enrollmentId: _requiredResponseString(payload, 'enrollment_id', label),
      source: _requiredResponseString(payload, 'source', label),
    );
  }
}

@immutable
class DirectAccessGrantResponse {
  const DirectAccessGrantResponse({
    required this.status,
    required this.requestId,
    required this.auditEventId,
    required this.targetUserId,
    required this.targetEmail,
    required this.membershipResult,
    required this.requestedCourses,
    required this.requestedFamilies,
    required this.expandedCourses,
    required this.createdEnrollments,
    required this.existingEnrollments,
  });

  final String status;
  final String requestId;
  final String auditEventId;
  final String targetUserId;
  final String? targetEmail;
  final DirectAccessGrantMembershipResult membershipResult;
  final List<String> requestedCourses;
  final List<String> requestedFamilies;
  final List<String> expandedCourses;
  final List<DirectAccessGrantCreatedEnrollment> createdEnrollments;
  final List<DirectAccessGrantExistingEnrollment> existingEnrollments;

  bool get isIdempotentReplay => status == 'idempotent_replay';

  factory DirectAccessGrantResponse.fromResponse(
    Object? payload, {
    String label = 'DirectAccessGrantResponse',
  }) {
    final membershipPayload = _requireResponseField(
      payload,
      'membership_result',
      label,
    );
    final createdEnrollmentItems = _requiredResponseList(
      payload,
      'created_enrollments',
      label,
    );
    final existingEnrollmentItems = _requiredResponseList(
      payload,
      'existing_enrollments',
      label,
    );
    return DirectAccessGrantResponse(
      status: _requiredResponseString(payload, 'status', label),
      requestId: _requiredResponseString(payload, 'request_id', label),
      auditEventId: _requiredResponseString(payload, 'audit_event_id', label),
      targetUserId: _requiredResponseString(payload, 'target_user_id', label),
      targetEmail: _nullableResponseString(payload, 'target_email', label),
      membershipResult: DirectAccessGrantMembershipResult.fromResponse(
        membershipPayload,
        label: '$label.membership_result',
      ),
      requestedCourses: _requiredResponseStringList(
        payload,
        'requested_courses',
        label,
      ),
      requestedFamilies: _requiredResponseStringList(
        payload,
        'requested_families',
        label,
      ),
      expandedCourses: _requiredResponseStringList(
        payload,
        'expanded_courses',
        label,
      ),
      createdEnrollments: createdEnrollmentItems
          .map(
            (item) => DirectAccessGrantCreatedEnrollment.fromResponse(
              item,
              label: '$label.created_enrollments[]',
            ),
          )
          .toList(growable: false),
      existingEnrollments: existingEnrollmentItems
          .map(
            (item) => DirectAccessGrantExistingEnrollment.fromResponse(
              item,
              label: '$label.existing_enrollments[]',
            ),
          )
          .toList(growable: false),
    );
  }
}
