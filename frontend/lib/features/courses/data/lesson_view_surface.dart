import 'package:flutter/foundation.dart';

import 'package:aveli/data/models/text_bundle.dart';
import 'package:aveli/editor/document/lesson_document.dart';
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

String? _nullableResponseString(Object? payload, String key, String label) {
  if (payload is Map && !payload.containsKey(key)) {
    return null;
  }
  final value = _requireResponseField(payload, key, label);
  if (value == null) {
    return null;
  }
  if (value is String) {
    return value;
  }
  throw StateError('$label field "$key" must be a string or null');
}

DateTime? _nullableResponseDateTime(Object? payload, String key, String label) {
  final raw = _nullableResponseString(payload, key, label);
  if (raw == null) {
    return null;
  }
  return DateTime.parse(raw);
}

int _requiredResponseInt(Object? payload, String key, String label) {
  final value = _requireResponseField(payload, key, label);
  if (value is int) {
    return value;
  }
  throw StateError('$label field "$key" must be an int');
}

bool _requiredResponseBool(Object? payload, String key, String label) {
  final value = _requireResponseField(payload, key, label);
  if (value is bool) {
    return value;
  }
  throw StateError('$label field "$key" must be a bool');
}

void _forbidResponseField(Object? payload, String key, String label) {
  if (payload is Map && payload.containsKey(key)) {
    throw StateError('$label must not include field: $key');
  }
}

List<Object?> _requiredResponseList(Object? payload, String key, String label) {
  final value = _requireResponseField(payload, key, label);
  if (value is List) {
    return List<Object?>.from(value);
  }
  throw StateError('$label field "$key" must be a list');
}

Map<String, Object?>? _nullableResponseMap(
  Object? payload,
  String key,
  String label,
) {
  if (payload is Map && !payload.containsKey(key)) {
    return null;
  }
  final value = _requireResponseField(payload, key, label);
  if (value == null) {
    return null;
  }
  if (value is Map) {
    return Map<String, Object?>.from(value);
  }
  throw StateError('$label field "$key" must be an object or null');
}

@immutable
class CourseAccessLessonReleaseAction {
  const CourseAccessLessonReleaseAction({
    required this.type,
    required this.enabled,
    required this.target,
  });

  final String type;
  final bool enabled;
  final Map<String, Object?>? target;

  factory CourseAccessLessonReleaseAction.fromResponse(Object? payload) {
    return CourseAccessLessonReleaseAction(
      type: _requiredResponseString(
        payload,
        'type',
        'CourseAccessLessonReleaseAction',
      ),
      enabled: _requiredResponseBool(
        payload,
        'enabled',
        'CourseAccessLessonReleaseAction',
      ),
      target: _nullableResponseMap(
        payload,
        'target',
        'CourseAccessLessonReleaseAction',
      ),
    );
  }
}

@immutable
class CourseAccessLessonReleaseProjection {
  const CourseAccessLessonReleaseProjection({
    required this.projectionVersion,
    required this.sourceAuthority,
    required this.sourceId,
    required this.courseId,
    required this.enrollmentId,
    required this.lessonId,
    required this.lessonPosition,
    required this.lessonTitle,
    required this.state,
    required this.reasonCode,
    required this.unlockAt,
    required this.displayUnlockAt,
    required this.messageTextId,
    required this.message,
    required this.action,
  });

  final String projectionVersion;
  final String sourceAuthority;
  final String sourceId;
  final String courseId;
  final String? enrollmentId;
  final String lessonId;
  final int lessonPosition;
  final String? lessonTitle;
  final String state;
  final String reasonCode;
  final DateTime? unlockAt;
  final DateTime? displayUnlockAt;
  final String? messageTextId;
  final String? message;
  final CourseAccessLessonReleaseAction action;

  bool get isLockedByDrip =>
      state == 'locked_by_drip' && reasonCode == 'drip_locked';

  factory CourseAccessLessonReleaseProjection.fromResponse(Object? payload) {
    return CourseAccessLessonReleaseProjection(
      projectionVersion: _requiredResponseString(
        payload,
        'projection_version',
        'CourseAccessLessonReleaseProjection',
      ),
      sourceAuthority: _requiredResponseString(
        payload,
        'source_authority',
        'CourseAccessLessonReleaseProjection',
      ),
      sourceId: _requiredResponseString(
        payload,
        'source_id',
        'CourseAccessLessonReleaseProjection',
      ),
      courseId: _requiredResponseString(
        payload,
        'course_id',
        'CourseAccessLessonReleaseProjection',
      ),
      enrollmentId: _nullableResponseString(
        payload,
        'enrollment_id',
        'CourseAccessLessonReleaseProjection',
      ),
      lessonId: _requiredResponseString(
        payload,
        'lesson_id',
        'CourseAccessLessonReleaseProjection',
      ),
      lessonPosition: _requiredResponseInt(
        payload,
        'lesson_position',
        'CourseAccessLessonReleaseProjection',
      ),
      lessonTitle: _nullableResponseString(
        payload,
        'lesson_title',
        'CourseAccessLessonReleaseProjection',
      ),
      state: _requiredResponseString(
        payload,
        'state',
        'CourseAccessLessonReleaseProjection',
      ),
      reasonCode: _requiredResponseString(
        payload,
        'reason_code',
        'CourseAccessLessonReleaseProjection',
      ),
      unlockAt: _nullableResponseDateTime(
        payload,
        'unlock_at',
        'CourseAccessLessonReleaseProjection',
      ),
      displayUnlockAt: _nullableResponseDateTime(
        payload,
        'display_unlock_at',
        'CourseAccessLessonReleaseProjection',
      ),
      messageTextId: _nullableResponseString(
        payload,
        'message_text_id',
        'CourseAccessLessonReleaseProjection',
      ),
      message: _nullableResponseString(
        payload,
        'message',
        'CourseAccessLessonReleaseProjection',
      ),
      action: CourseAccessLessonReleaseAction.fromResponse(
        _requireResponseField(
          payload,
          'action',
          'CourseAccessLessonReleaseProjection',
        ),
      ),
    );
  }
}

@immutable
class LessonViewSurface {
  LessonViewSurface({
    required this.lesson,
    required this.navigation,
    required this.access,
    required this.progression,
    required List<LessonViewMediaItem> media,
    List<LessonViewExercise> exercises = const <LessonViewExercise>[],
    this.cta,
    this.pricing,
    this.lessonRelease,
    this.completion,
    List<TextBundle> textBundles = const <TextBundle>[],
  }) : media = List<LessonViewMediaItem>.unmodifiable(media),
       exercises = List<LessonViewExercise>.unmodifiable(exercises),
       textBundles = List<TextBundle>.unmodifiable(textBundles);

  final LessonViewLesson lesson;
  final LessonViewNavigation navigation;
  final LessonViewAccess access;
  final LessonViewProgression progression;
  final LessonViewCompletion? completion;
  final List<LessonViewMediaItem> media;
  final List<LessonViewExercise> exercises;
  final LessonViewCTA? cta;
  final LessonViewPricing? pricing;
  final CourseAccessLessonReleaseProjection? lessonRelease;
  final List<TextBundle> textBundles;

  factory LessonViewSurface.fromResponse(
    Object? payload, {
    String label = 'LessonViewSurface',
  }) {
    final ctaPayload = _nullableResponseMap(payload, 'cta', label);
    final pricingPayload = _nullableResponseMap(payload, 'pricing', label);
    final completionPayload = _nullableResponseMap(payload, 'completion', label);
    final lessonReleasePayload = _nullableResponseMap(
      payload,
      'lesson_release',
      label,
    );
    return LessonViewSurface(
      lesson: LessonViewLesson.fromResponse(
        _requireResponseField(payload, 'lesson', label),
      ),
      navigation: LessonViewNavigation.fromResponse(
        _requireResponseField(payload, 'navigation', label),
      ),
      access: LessonViewAccess.fromResponse(
        _requireResponseField(payload, 'access', label),
      ),
      cta: ctaPayload == null ? null : LessonViewCTA.fromResponse(ctaPayload),
      pricing: pricingPayload == null
          ? null
          : LessonViewPricing.fromResponse(pricingPayload),
      completion: completionPayload == null
          ? null
          : LessonViewCompletion.fromResponse(completionPayload),
      lessonRelease: lessonReleasePayload == null
          ? null
          : CourseAccessLessonReleaseProjection.fromResponse(
              lessonReleasePayload,
            ),
      textBundles: parseTextBundles(
        _requireResponseField(payload, 'text_bundles', label),
        label: label,
      ),
      progression: LessonViewProgression.fromResponse(
        _requireResponseField(payload, 'progression', label),
      ),
      media: _requiredResponseList(
        payload,
        'media',
        label,
      ).map(LessonViewMediaItem.fromResponse).toList(growable: false),
      exercises: _lessonViewExercisesFromResponse(payload, label),
    );
  }
}

List<LessonViewExercise> _lessonViewExercisesFromResponse(
  Object? payload,
  String label,
) {
  if (payload is Map && !payload.containsKey('exercises')) {
    return const <LessonViewExercise>[];
  }
  return _requiredResponseList(
    payload,
    'exercises',
    label,
  ).map(LessonViewExercise.fromResponse).toList(growable: false);
}

@immutable
class LessonViewLesson {
  const LessonViewLesson({
    required this.id,
    required this.courseId,
    required this.lessonTitle,
    required this.position,
    this.contentDocument,
  });

  final String id;
  final String courseId;
  final String lessonTitle;
  final int position;
  final LessonDocument? contentDocument;

  factory LessonViewLesson.fromResponse(Object? payload) {
    final contentPayload = _nullableResponseMap(
      payload,
      'content_document',
      'LessonViewLesson',
    );
    return LessonViewLesson(
      id: _requiredResponseString(payload, 'id', 'LessonViewLesson'),
      courseId: _requiredResponseString(
        payload,
        'course_id',
        'LessonViewLesson',
      ),
      lessonTitle: _requiredResponseString(
        payload,
        'lesson_title',
        'LessonViewLesson',
      ),
      position: _requiredResponseInt(payload, 'position', 'LessonViewLesson'),
      contentDocument: contentPayload == null
          ? null
          : LessonDocument.fromJson(contentPayload),
    );
  }
}

@immutable
class LessonViewNavigation {
  const LessonViewNavigation({
    required this.previousLessonId,
    required this.nextLessonId,
  });

  final String? previousLessonId;
  final String? nextLessonId;

  factory LessonViewNavigation.fromResponse(Object? payload) {
    return LessonViewNavigation(
      previousLessonId: _nullableResponseString(
        payload,
        'previous_lesson_id',
        'LessonViewNavigation',
      ),
      nextLessonId: _nullableResponseString(
        payload,
        'next_lesson_id',
        'LessonViewNavigation',
      ),
    );
  }
}

@immutable
class LessonViewAccess {
  const LessonViewAccess({
    required this.hasAccess,
    required this.isEnrolled,
    required this.isInDrip,
    required this.isPremium,
    required this.canEnroll,
    required this.canPurchase,
  });

  final bool hasAccess;
  final bool isEnrolled;
  final bool isInDrip;
  final bool isPremium;
  final bool canEnroll;
  final bool canPurchase;

  factory LessonViewAccess.fromResponse(Object? payload) {
    return LessonViewAccess(
      hasAccess: _requiredResponseBool(
        payload,
        'has_access',
        'LessonViewAccess',
      ),
      isEnrolled: _requiredResponseBool(
        payload,
        'is_enrolled',
        'LessonViewAccess',
      ),
      isInDrip: _requiredResponseBool(
        payload,
        'is_in_drip',
        'LessonViewAccess',
      ),
      isPremium: _requiredResponseBool(
        payload,
        'is_premium',
        'LessonViewAccess',
      ),
      canEnroll: _requiredResponseBool(
        payload,
        'can_enroll',
        'LessonViewAccess',
      ),
      canPurchase: _requiredResponseBool(
        payload,
        'can_purchase',
        'LessonViewAccess',
      ),
    );
  }
}

@immutable
class LessonViewCTA {
  const LessonViewCTA({
    required this.type,
    this.textId = '',
    required this.enabled,
    this.reasonCode,
    this.reasonText,
    this.price,
    this.action,
  });

  final String type;
  final String textId;
  final bool enabled;
  final String? reasonCode;
  final String? reasonText;
  final Map<String, Object?>? price;
  final Map<String, Object?>? action;

  factory LessonViewCTA.fromResponse(Object? payload) {
    return LessonViewCTA(
      type: _requiredResponseString(payload, 'type', 'LessonViewCTA'),
      textId: _requiredResponseString(payload, 'text_id', 'LessonViewCTA'),
      enabled: _requiredResponseBool(payload, 'enabled', 'LessonViewCTA'),
      reasonCode: _nullableResponseString(
        payload,
        'reason_code',
        'LessonViewCTA',
      ),
      reasonText: _nullableResponseString(
        payload,
        'reason_text',
        'LessonViewCTA',
      ),
      price: _nullableResponseMap(payload, 'price', 'LessonViewCTA'),
      action: _nullableResponseMap(payload, 'action', 'LessonViewCTA'),
    );
  }
}

@immutable
class LessonViewPricing {
  const LessonViewPricing({
    required this.priceAmountCents,
    required this.priceCurrency,
    required this.formatted,
  });

  final int priceAmountCents;
  final String priceCurrency;
  final String formatted;

  factory LessonViewPricing.fromResponse(Object? payload) {
    return LessonViewPricing(
      priceAmountCents: _requiredResponseInt(
        payload,
        'price_amount_cents',
        'LessonViewPricing',
      ),
      priceCurrency: _requiredResponseString(
        payload,
        'price_currency',
        'LessonViewPricing',
      ),
      formatted: _requiredResponseString(
        payload,
        'formatted',
        'LessonViewPricing',
      ),
    );
  }
}

@immutable
class LessonViewCompletion {
  const LessonViewCompletion({
    required this.completed,
    required this.completedAt,
  });

  final bool completed;
  final DateTime? completedAt;

  factory LessonViewCompletion.fromResponse(Object? payload) {
    const label = 'LessonViewCompletion';
    final completed = _requiredResponseBool(payload, 'completed', label);
    _requireResponseField(payload, 'completed_at', label);
    final completedAt = _nullableResponseDateTime(payload, 'completed_at', label);
    if (completed != (completedAt != null)) {
      throw StateError('$label requires matching timestamp evidence');
    }
    return LessonViewCompletion(completed: completed, completedAt: completedAt);
  }
}

@immutable
class LessonViewProgression {
  const LessonViewProgression({required this.unlocked, required this.reason});

  final bool unlocked;
  final String reason;

  factory LessonViewProgression.fromResponse(Object? payload) {
    return LessonViewProgression(
      unlocked: _requiredResponseBool(
        payload,
        'unlocked',
        'LessonViewProgression',
      ),
      reason: _requiredResponseString(
        payload,
        'reason',
        'LessonViewProgression',
      ),
    );
  }
}

@immutable
class LessonViewExerciseProgression {
  const LessonViewExerciseProgression({
    required this.unlocked,
    required this.reason,
    this.isOptional = false,
  });

  final bool unlocked;
  final String reason;
  final bool isOptional;

  factory LessonViewExerciseProgression.fromResponse(Object? payload) {
    return LessonViewExerciseProgression(
      unlocked: _requiredResponseBool(
        payload,
        'unlocked',
        'LessonViewExerciseProgression',
      ),
      reason: _requiredResponseString(
        payload,
        'reason',
        'LessonViewExerciseProgression',
      ),
      isOptional: _requiredResponseBool(
        payload,
        'is_optional',
        'LessonViewExerciseProgression',
      ),
    );
  }
}

@immutable
class LessonViewExercise {
  LessonViewExercise({
    required this.exerciseId,
    required this.lessonId,
    required this.exerciseTitle,
    required this.position,
    required this.progression,
    required List<LessonViewExerciseMediaItem> media,
    this.contentDocument,
  }) : media = List<LessonViewExerciseMediaItem>.unmodifiable(media);

  final String exerciseId;
  final String lessonId;
  final String exerciseTitle;
  final int position;
  final LessonViewExerciseProgression progression;
  final LessonDocument? contentDocument;
  final List<LessonViewExerciseMediaItem> media;

  factory LessonViewExercise.fromResponse(Object? payload) {
    final contentPayload = _nullableResponseMap(
      payload,
      'content_document',
      'LessonViewExercise',
    );
    final media = _requiredResponseList(
      payload,
      'media',
      'LessonViewExercise',
    ).map(LessonViewExerciseMediaItem.fromResponse).toList(growable: false);
    return LessonViewExercise(
      exerciseId: _requiredResponseString(
        payload,
        'exercise_id',
        'LessonViewExercise',
      ),
      lessonId: _requiredResponseString(
        payload,
        'lesson_id',
        'LessonViewExercise',
      ),
      exerciseTitle: _requiredResponseString(
        payload,
        'exercise_title',
        'LessonViewExercise',
      ),
      position: _requiredResponseInt(payload, 'position', 'LessonViewExercise'),
      progression: LessonViewExerciseProgression.fromResponse(
        _requireResponseField(payload, 'progression', 'LessonViewExercise'),
      ),
      contentDocument: contentPayload == null
          ? null
          : LessonDocument.fromJson(contentPayload),
      media: media,
    );
  }
}

@immutable
class LessonViewExerciseMediaItem {
  const LessonViewExerciseMediaItem({
    required this.exerciseMediaId,
    required this.position,
    required this.mediaType,
    required this.media,
  });

  final String exerciseMediaId;
  final int position;
  final String mediaType;
  final ResolvedMediaData media;

  factory LessonViewExerciseMediaItem.fromResponse(Object? payload) {
    _forbidResponseField(
      payload,
      'lesson_media_id',
      'LessonViewExerciseMediaItem',
    );
    _forbidResponseField(
      payload,
      'media_asset_id',
      'LessonViewExerciseMediaItem',
    );
    return LessonViewExerciseMediaItem(
      exerciseMediaId: _requiredResponseString(
        payload,
        'exercise_media_id',
        'LessonViewExerciseMediaItem',
      ),
      position: _requiredResponseInt(
        payload,
        'position',
        'LessonViewExerciseMediaItem',
      ),
      mediaType: _requiredResponseString(
        payload,
        'media_type',
        'LessonViewExerciseMediaItem',
      ),
      media: _requiredExerciseViewMedia(payload),
    );
  }

  static ResolvedMediaData _requiredExerciseViewMedia(Object? payload) {
    final value = _requireResponseField(
      payload,
      'media',
      'LessonViewExerciseMediaItem',
    );
    if (value is Map) {
      return ResolvedMediaData.fromJson(Map<String, dynamic>.from(value));
    }
    throw StateError(
      'LessonViewExerciseMediaItem field "media" must be an object',
    );
  }
}

@immutable
class LessonViewMediaItem {
  const LessonViewMediaItem({
    required this.lessonMediaId,
    required this.position,
    required this.mediaType,
    required this.media,
    this.displayOrientation,
  });

  final String lessonMediaId;
  final int position;
  final String mediaType;
  final ResolvedMediaData media;
  final LessonVideoDisplayOrientation? displayOrientation;

  factory LessonViewMediaItem.fromResponse(Object? payload) {
    final mediaType = _requiredResponseString(
      payload,
      'media_type',
      'LessonViewMediaItem',
    );
    return LessonViewMediaItem(
      lessonMediaId: _requiredResponseString(
        payload,
        'lesson_media_id',
        'LessonViewMediaItem',
      ),
      position: _requiredResponseInt(
        payload,
        'position',
        'LessonViewMediaItem',
      ),
      mediaType: mediaType,
      media: _requiredLessonViewMedia(payload),
      displayOrientation: LessonVideoDisplayOrientation.fromPlacementPayload(
        payload,
        mediaType: mediaType,
        label: 'LessonViewMediaItem',
      ),
    );
  }

  static ResolvedMediaData _requiredLessonViewMedia(Object? payload) {
    final value = _requireResponseField(
      payload,
      'media',
      'LessonViewMediaItem',
    );
    if (value is Map) {
      return ResolvedMediaData.fromJson(Map<String, dynamic>.from(value));
    }
    throw StateError('LessonViewMediaItem field "media" must be an object');
  }
}
