import 'package:flutter/foundation.dart';
import 'package:aveli/features/offers/data/education_offer_facts.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/offers/data/special_offer_price_quote.dart';
import 'package:aveli/shared/utils/course_cover_contract.dart';

enum DiscoveryFeedSurface {
  landingIntro('landing_intro'),
  landingPopular('landing_popular'),
  home('home'),
  courseCatalog('course_catalog'),
  aveliJourney('aveli_journey');

  const DiscoveryFeedSurface(this.backendValue);

  final String backendValue;
}

Object? _requiredField(Object? payload, String fieldName) {
  switch (payload) {
    case final Map data when data.containsKey(fieldName):
      return data[fieldName];
    case final Map _:
      throw StateError('Missing required field: $fieldName');
    default:
      throw StateError('Invalid discovery payload for $fieldName');
  }
}

Object? _optionalField(Object? payload, String fieldName) {
  switch (payload) {
    case final Map data when data.containsKey(fieldName):
      return data[fieldName];
    case final Map _:
      return null;
    default:
      throw StateError('Invalid discovery payload for $fieldName');
  }
}

String _requireString(Object? value, String fieldName) {
  switch (value) {
    case final String text when text.trim().isNotEmpty:
      return text.trim();
    default:
      throw StateError('Invalid discovery field: $fieldName');
  }
}

String? _optionalString(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final String text:
      final normalized = text.trim();
      return normalized.isEmpty ? null : normalized;
    default:
      throw StateError('Invalid discovery field: $fieldName');
  }
}

int _requireInt(Object? value, String fieldName) {
  switch (value) {
    case final int number:
      return number;
    default:
      throw StateError('Invalid discovery field: $fieldName');
  }
}

int? _optionalInt(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final int number:
      return number;
    default:
      throw StateError('Invalid discovery field: $fieldName');
  }
}

double? _optionalDouble(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final double number:
      return number;
    case final int number:
      return number.toDouble();
    default:
      throw StateError('Invalid discovery field: $fieldName');
  }
}

bool _requireBool(Object? value, String fieldName) {
  switch (value) {
    case final bool flag:
      return flag;
    default:
      throw StateError('Invalid discovery field: $fieldName');
  }
}

List<Object?> _requireList(Object? value, String fieldName) {
  switch (value) {
    case final List items:
      return List<Object?>.unmodifiable(items);
    default:
      throw StateError('Invalid discovery field: $fieldName');
  }
}

Map<String, Object?>? _optionalMap(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final Map data:
      return Map<String, Object?>.unmodifiable(
        data.map((key, value) => MapEntry(key.toString(), value)),
      );
    default:
      throw StateError('Invalid discovery field: $fieldName');
  }
}

CourseCoverData? _optionalCourseCover(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final Map<String, dynamic> data:
      return CourseCoverData.fromJson(data);
    case final Map data:
      return CourseCoverData.fromJson(Map<String, dynamic>.from(data));
    default:
      throw StateError('Invalid discovery field: $fieldName');
  }
}

@immutable
class DiscoveryFeed {
  const DiscoveryFeed({
    required this.surface,
    required this.items,
    required this.metadata,
  });

  final String surface;
  final List<DiscoveryItem> items;
  final DiscoveryFeedMetadata metadata;

  factory DiscoveryFeed.empty(DiscoveryFeedSurface surface) {
    return DiscoveryFeed(
      surface: surface.backendValue,
      items: const <DiscoveryItem>[],
      metadata: DiscoveryFeedMetadata(
        surface: surface.backendValue,
        itemCount: 0,
        courseCount: 0,
        specialOfferCount: 0,
        algorithmVersion: 'empty_test_feed',
        densityPolicyVersion: 'empty_test_feed',
        candidateSetHash: 'empty',
      ),
    );
  }

  factory DiscoveryFeed.fromResponse(Object? payload) {
    return DiscoveryFeed(
      surface: _requireString(_requiredField(payload, 'surface'), 'surface'),
      items: _requireList(
        _requiredField(payload, 'items'),
        'items',
      ).map(DiscoveryItem.fromResponse).toList(growable: false),
      metadata: DiscoveryFeedMetadata.fromResponse(
        _requiredField(payload, 'metadata'),
      ),
    );
  }
}

@immutable
class DiscoveryFeedMetadata {
  const DiscoveryFeedMetadata({
    required this.surface,
    required this.itemCount,
    required this.courseCount,
    required this.specialOfferCount,
    required this.algorithmVersion,
    required this.densityPolicyVersion,
    required this.candidateSetHash,
  });

  final String surface;
  final int itemCount;
  final int courseCount;
  final int specialOfferCount;
  final String algorithmVersion;
  final String densityPolicyVersion;
  final String candidateSetHash;

  factory DiscoveryFeedMetadata.fromResponse(Object? payload) {
    return DiscoveryFeedMetadata(
      surface: _requireString(_requiredField(payload, 'surface'), 'surface'),
      itemCount: _requireInt(
        _requiredField(payload, 'item_count'),
        'item_count',
      ),
      courseCount: _requireInt(
        _requiredField(payload, 'course_count'),
        'course_count',
      ),
      specialOfferCount: _requireInt(
        _requiredField(payload, 'special_offer_count'),
        'special_offer_count',
      ),
      algorithmVersion: _requireString(
        _requiredField(payload, 'algorithm_version'),
        'algorithm_version',
      ),
      densityPolicyVersion: _requireString(
        _requiredField(payload, 'density_policy_version'),
        'density_policy_version',
      ),
      candidateSetHash: _requireString(
        _requiredField(payload, 'candidate_set_hash'),
        'candidate_set_hash',
      ),
    );
  }
}

sealed class DiscoveryItem {
  const DiscoveryItem({required this.type, required this.placement});

  final String type;
  final DiscoveryPlacementData? placement;

  factory DiscoveryItem.fromResponse(Object? payload) {
    final type = _optionalString(_requiredField(payload, 'type'), 'type');
    return switch (type) {
      'course' => DiscoveryCourseItem.fromResponse(payload),
      'special_offer' => DiscoverySpecialOfferItem.fromResponse(payload),
      final String value => UnknownDiscoveryItem(type: value),
      null => const UnknownDiscoveryItem(type: 'unknown'),
    };
  }
}

@immutable
class DiscoveryCourseItem extends DiscoveryItem {
  const DiscoveryCourseItem({
    required this.course,
    required this.cta,
    required this.access,
    required this.itemPlacement,
  }) : super(type: 'course', placement: itemPlacement);

  final CourseSummary course;
  final DiscoveryCtaData cta;
  final DiscoveryAccessData access;
  final DiscoveryPlacementData itemPlacement;

  factory DiscoveryCourseItem.fromResponse(Object? payload) {
    return DiscoveryCourseItem(
      course: CourseSummary.fromResponse(_requiredField(payload, 'course')),
      cta: DiscoveryCtaData.fromResponse(_requiredField(payload, 'cta')),
      access: DiscoveryAccessData.fromResponse(
        _requiredField(payload, 'access'),
      ),
      itemPlacement: DiscoveryPlacementData.fromResponse(
        _requiredField(payload, 'placement'),
      ),
    );
  }
}

@immutable
class SpecialOfferValueSummaryData {
  const SpecialOfferValueSummaryData({
    required this.packagePriceText,
    required this.calculationText,
    this.savingText,
    this.giftTrioSavingText,
    this.coursePricesCents = const {},
    this.membershipValueCents,
    this.separateTotalCents,
  });

  final String packagePriceText;
  final String calculationText;
  final String? savingText;
  final String? giftTrioSavingText;
  final Map<String, int> coursePricesCents;
  final int? membershipValueCents;
  final int? separateTotalCents;

  factory SpecialOfferValueSummaryData.fromResponse(Object? payload) {
    final prices = _optionalField(payload, 'course_prices_cents');
    return SpecialOfferValueSummaryData(
      giftTrioSavingText: _optionalString(
        _optionalField(payload, 'gift_trio_saving_text'),
        'gift_trio_saving_text',
      ),
      coursePricesCents: prices is Map
          ? Map<String, int>.from(prices)
          : const {},
      membershipValueCents: _optionalInt(
        _optionalField(payload, 'membership_value_cents'),
        'membership_value_cents',
      ),
      separateTotalCents: _optionalInt(
        _optionalField(payload, 'separate_total_cents'),
        'separate_total_cents',
      ),
      packagePriceText: _requireString(
        _requiredField(payload, 'package_price_text'),
        'package_price_text',
      ),
      calculationText: _requireString(
        _requiredField(payload, 'calculation_text'),
        'calculation_text',
      ),
      savingText: _optionalString(
        _optionalField(payload, 'saving_text'),
        'saving_text',
      ),
    );
  }
}

@immutable
class DiscoverySpecialOfferItem extends DiscoveryItem {
  const DiscoverySpecialOfferItem({
    required this.id,
    required this.productTitle,
    required this.productTagline,
    required this.packageDescription,
    required this.formattedPrice,
    this.priceQuote,
    this.priceComparisonText,
    this.valueSummary,
    this.educationFacts,
    required this.teacher,
    required this.image,
    this.video,
    required this.includedCourseCount,
    required this.includedCourses,
    required this.readiness,
    required this.checkoutReady,
    required this.checkoutAvailable,
    required this.cta,
    required this.access,
    required this.itemPlacement,
  }) : super(type: 'special_offer', placement: itemPlacement);

  final String id;
  final String productTitle;
  final String? productTagline;
  final String packageDescription;
  final String? formattedPrice;
  final SpecialOfferPriceQuote? priceQuote;
  final String? priceComparisonText;
  final SpecialOfferValueSummaryData? valueSummary;
  final EducationOfferFacts? educationFacts;
  final DiscoveryTeacherSummary? teacher;
  final DiscoverySpecialOfferImage? image;

  final DiscoverySpecialOfferVideo? video;
  final int includedCourseCount;
  final List<DiscoveryIncludedCoursePreview> includedCourses;
  final DiscoverySpecialOfferReadiness readiness;
  final bool checkoutReady;
  final bool checkoutAvailable;
  final DiscoveryCtaData cta;
  final DiscoveryAccessData access;
  final DiscoveryPlacementData itemPlacement;

  factory DiscoverySpecialOfferItem.fromResponse(Object? payload) {
    return DiscoverySpecialOfferItem(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      productTitle: _requireString(
        _requiredField(payload, 'product_title'),
        'product_title',
      ),
      productTagline: _optionalString(
        _requiredField(payload, 'product_tagline'),
        'product_tagline',
      ),
      packageDescription: _requireString(
        _requiredField(payload, 'package_description'),
        'package_description',
      ),
      formattedPrice: _optionalString(
        _optionalField(payload, 'formatted_price'),
        'formatted_price',
      ),
      priceQuote: switch (_optionalField(payload, 'price_quote')) {
        null => null,
        final Object quote => SpecialOfferPriceQuote.fromResponse(quote),
      },
      priceComparisonText: _optionalString(
        _optionalField(payload, 'price_comparison_text'),
        'price_comparison_text',
      ),
      valueSummary: switch (_optionalField(payload, 'value_summary')) {
        null => null,
        final Object summary => SpecialOfferValueSummaryData.fromResponse(
          summary,
        ),
      },
      educationFacts: _optionalField(payload, 'education_facts') == null
          ? null
          : EducationOfferFacts.maybeFromResponse(
              _optionalField(payload, 'education_facts'),
            ),
      teacher: switch (_requiredField(payload, 'teacher')) {
        null => null,
        final Object teacher => DiscoveryTeacherSummary.fromResponse(teacher),
      },
      image: switch (_requiredField(payload, 'image')) {
        null => null,
        final Object image => DiscoverySpecialOfferImage.fromResponse(image),
      },
      video: switch (_optionalField(payload, 'video')) {
        null => null,
        final Object video => DiscoverySpecialOfferVideo.fromResponse(video),
      },
      includedCourseCount: _requireInt(
        _requiredField(payload, 'included_course_count'),
        'included_course_count',
      ),
      includedCourses:
          _requireList(
                _requiredField(payload, 'included_courses'),
                'included_courses',
              )
              .map(DiscoveryIncludedCoursePreview.fromResponse)
              .toList(growable: false),
      readiness: DiscoverySpecialOfferReadiness.fromResponse(
        _requiredField(payload, 'readiness'),
      ),
      checkoutReady: _requireBool(
        _requiredField(payload, 'checkout_ready'),
        'checkout_ready',
      ),
      checkoutAvailable: _requireBool(
        _requiredField(payload, 'checkout_available'),
        'checkout_available',
      ),
      cta: DiscoveryCtaData.fromResponse(_requiredField(payload, 'cta')),
      access: DiscoveryAccessData.fromResponse(
        _requiredField(payload, 'access'),
      ),
      itemPlacement: DiscoveryPlacementData.fromResponse(
        _requiredField(payload, 'placement'),
      ),
    );
  }
}

@immutable
class UnknownDiscoveryItem extends DiscoveryItem {
  const UnknownDiscoveryItem({required super.type}) : super(placement: null);
}

@immutable
class DiscoveryPlacementData {
  const DiscoveryPlacementData({
    required this.surface,
    required this.position,
    required this.itemKey,
    required this.itemType,
    required this.algorithmVersion,
    required this.densityPolicyVersion,
    required this.candidateSetHash,
  });

  final String surface;
  final int position;
  final String itemKey;
  final String itemType;
  final String algorithmVersion;
  final String densityPolicyVersion;
  final String candidateSetHash;

  factory DiscoveryPlacementData.fromResponse(Object? payload) {
    return DiscoveryPlacementData(
      surface: _requireString(_requiredField(payload, 'surface'), 'surface'),
      position: _requireInt(_requiredField(payload, 'position'), 'position'),
      itemKey: _requireString(_requiredField(payload, 'item_key'), 'item_key'),
      itemType: _requireString(
        _requiredField(payload, 'item_type'),
        'item_type',
      ),
      algorithmVersion: _requireString(
        _requiredField(payload, 'algorithm_version'),
        'algorithm_version',
      ),
      densityPolicyVersion: _requireString(
        _requiredField(payload, 'density_policy_version'),
        'density_policy_version',
      ),
      candidateSetHash: _requireString(
        _requiredField(payload, 'candidate_set_hash'),
        'candidate_set_hash',
      ),
    );
  }
}

@immutable
class DiscoveryCtaData {
  const DiscoveryCtaData({
    required this.type,
    required this.textId,
    required this.enabled,
    required this.action,
    required this.reasonCode,
  });

  final String type;
  final String textId;
  final bool enabled;
  final Map<String, Object?>? action;
  final String? reasonCode;

  factory DiscoveryCtaData.fromResponse(Object? payload) {
    return DiscoveryCtaData(
      type: _requireString(_requiredField(payload, 'type'), 'type'),
      textId: _requireString(_requiredField(payload, 'text_id'), 'text_id'),
      enabled: _requireBool(_requiredField(payload, 'enabled'), 'enabled'),
      action: _optionalMap(_requiredField(payload, 'action'), 'action'),
      reasonCode: _optionalString(
        _requiredField(payload, 'reason_code'),
        'reason_code',
      ),
    );
  }
}

@immutable
class DiscoveryAccessData {
  const DiscoveryAccessData({required this.state, required this.reasonCode});

  final String state;
  final String? reasonCode;

  factory DiscoveryAccessData.fromResponse(Object? payload) {
    return DiscoveryAccessData(
      state: _requireString(_requiredField(payload, 'state'), 'state'),
      reasonCode: _optionalString(
        _requiredField(payload, 'reason_code'),
        'reason_code',
      ),
    );
  }
}

@immutable
class DiscoveryTeacherSummary {
  const DiscoveryTeacherSummary({
    required this.teacherId,
    required this.displayName,
    this.profileImageUrl,
    this.shortBio,
    this.profilePath,
  });

  final String teacherId;
  final String? displayName;
  final String? profileImageUrl;
  final String? shortBio;
  final String? profilePath;

  factory DiscoveryTeacherSummary.fromResponse(Object? payload) {
    return DiscoveryTeacherSummary(
      teacherId: _requireString(
        _requiredField(payload, 'teacher_id'),
        'teacher_id',
      ),
      displayName: _optionalString(
        _requiredField(payload, 'display_name'),
        'display_name',
      ),
      profileImageUrl: _optionalString(
        _optionalField(payload, 'profile_image_url'),
        'profile_image_url',
      ),
      shortBio: _optionalString(
        _optionalField(payload, 'short_bio'),
        'short_bio',
      ),
      profilePath: _optionalString(
        _optionalField(payload, 'profile_path'),
        'profile_path',
      ),
    );
  }
}

@immutable
class DiscoverySpecialOfferVideo {
  const DiscoverySpecialOfferVideo({
    required this.mediaId,
    required this.state,
    required this.resolvedUrl,
  });

  final String mediaId;
  final String state;
  final String resolvedUrl;

  factory DiscoverySpecialOfferVideo.fromResponse(Object? payload) {
    return DiscoverySpecialOfferVideo(
      mediaId: _requireString(_requiredField(payload, 'media_id'), 'media_id'),
      state: _requireString(_requiredField(payload, 'state'), 'state'),
      resolvedUrl: _requireString(
        _requiredField(payload, 'resolved_url'),
        'resolved_url',
      ),
    );
  }
}

@immutable
class DiscoverySpecialOfferImage {
  const DiscoverySpecialOfferImage({
    required this.mediaId,
    required this.state,
    required this.resolvedUrl,
    required this.compositorVersion,
    required this.outputWidth,
    required this.outputHeight,
    required this.aspectRatio,
  });

  final String mediaId;
  final String state;
  final String resolvedUrl;
  final String? compositorVersion;
  final int? outputWidth;
  final int? outputHeight;
  final double? aspectRatio;

  factory DiscoverySpecialOfferImage.fromResponse(Object? payload) {
    return DiscoverySpecialOfferImage(
      mediaId: _requireString(_requiredField(payload, 'media_id'), 'media_id'),
      state: _requireString(_requiredField(payload, 'state'), 'state'),
      resolvedUrl: _requireString(
        _requiredField(payload, 'resolved_url'),
        'resolved_url',
      ),
      compositorVersion: _optionalString(
        _requiredField(payload, 'compositor_version'),
        'compositor_version',
      ),
      outputWidth: _optionalInt(
        _requiredField(payload, 'output_width'),
        'output_width',
      ),
      outputHeight: _optionalInt(
        _requiredField(payload, 'output_height'),
        'output_height',
      ),
      aspectRatio: _optionalDouble(
        _requiredField(payload, 'aspect_ratio'),
        'aspect_ratio',
      ),
    );
  }
}

@immutable
class DiscoveryIncludedCoursePreview {
  const DiscoveryIncludedCoursePreview({
    required this.courseId,
    required this.slug,
    required this.title,
    required this.description,
    required this.position,
    required this.groupPosition,
    required this.lessonCount,
    required this.exerciseCount,
    required this.coverMediaId,
    required this.cover,
  });

  final String courseId;
  final String slug;
  final String title;
  final String description;
  final int position;
  final int? groupPosition;
  final int lessonCount;
  final int exerciseCount;
  final String? coverMediaId;
  final CourseCoverData? cover;

  factory DiscoveryIncludedCoursePreview.fromResponse(Object? payload) {
    return DiscoveryIncludedCoursePreview(
      courseId: _requireString(
        _requiredField(payload, 'course_id'),
        'course_id',
      ),
      slug: _requireString(_requiredField(payload, 'slug'), 'slug'),
      title: _requireString(_requiredField(payload, 'title'), 'title'),
      description: _requireString(
        _requiredField(payload, 'description'),
        'description',
      ),
      position: _requireInt(_requiredField(payload, 'position'), 'position'),
      groupPosition: _optionalInt(
        _requiredField(payload, 'group_position'),
        'group_position',
      ),
      lessonCount: _requireInt(
        _requiredField(payload, 'lesson_count'),
        'lesson_count',
      ),
      exerciseCount: _requireInt(
        _requiredField(payload, 'exercise_count'),
        'exercise_count',
      ),
      coverMediaId: _optionalString(
        _requiredField(payload, 'cover_media_id'),
        'cover_media_id',
      ),
      cover: _optionalCourseCover(_requiredField(payload, 'cover'), 'cover'),
    );
  }
}

@immutable
class DiscoverySpecialOfferReadiness {
  const DiscoverySpecialOfferReadiness({
    required this.lifecycleStatus,
    required this.productTitleReady,
    required this.productDescriptionReady,
    required this.productSurfaceReadyForDiscovery,
    required this.imageCurrent,
    required this.imageBlockedReason,
    required this.prepared,
    required this.sellable,
    required this.checkoutReady,
    required this.checkoutAvailable,
    required this.commerceStatus,
    required this.blockedReason,
    required this.readyForDiscovery,
  });

  final String lifecycleStatus;
  final bool productTitleReady;
  final bool productDescriptionReady;
  final bool productSurfaceReadyForDiscovery;
  final bool imageCurrent;
  final String? imageBlockedReason;
  final bool prepared;
  final bool sellable;
  final bool checkoutReady;
  final bool checkoutAvailable;
  final String? commerceStatus;
  final String? blockedReason;
  final bool readyForDiscovery;

  factory DiscoverySpecialOfferReadiness.fromResponse(Object? payload) {
    return DiscoverySpecialOfferReadiness(
      lifecycleStatus: _requireString(
        _requiredField(payload, 'lifecycle_status'),
        'lifecycle_status',
      ),
      productTitleReady: _requireBool(
        _requiredField(payload, 'product_title_ready'),
        'product_title_ready',
      ),
      productDescriptionReady: _requireBool(
        _requiredField(payload, 'product_description_ready'),
        'product_description_ready',
      ),
      productSurfaceReadyForDiscovery: _requireBool(
        _requiredField(payload, 'product_surface_ready_for_discovery'),
        'product_surface_ready_for_discovery',
      ),
      imageCurrent: _requireBool(
        _requiredField(payload, 'image_current'),
        'image_current',
      ),
      imageBlockedReason: _optionalString(
        _requiredField(payload, 'image_blocked_reason'),
        'image_blocked_reason',
      ),
      prepared: _requireBool(_requiredField(payload, 'prepared'), 'prepared'),
      sellable: _requireBool(_requiredField(payload, 'sellable'), 'sellable'),
      checkoutReady: _requireBool(
        _requiredField(payload, 'checkout_ready'),
        'checkout_ready',
      ),
      checkoutAvailable: _requireBool(
        _requiredField(payload, 'checkout_available'),
        'checkout_available',
      ),
      commerceStatus: _optionalString(
        _requiredField(payload, 'commerce_status'),
        'commerce_status',
      ),
      blockedReason: _optionalString(
        _requiredField(payload, 'blocked_reason'),
        'blocked_reason',
      ),
      readyForDiscovery: _requireBool(
        _requiredField(payload, 'ready_for_discovery'),
        'ready_for_discovery',
      ),
    );
  }
}

enum SpecialOfferPackageStructureVisibility {
  publicGeneric('public_generic'),
  publicNamed('public_named'),
  memberNamed('member_named');

  const SpecialOfferPackageStructureVisibility(this.backendValue);

  final String backendValue;

  static SpecialOfferPackageStructureVisibility fromResponse(
    Object? value,
    String fieldName,
  ) {
    final normalized = _requireString(value, fieldName);
    for (final visibility in values) {
      if (visibility.backendValue == normalized) return visibility;
    }
    throw StateError('Invalid discovery field: $fieldName');
  }
}

@immutable
class SpecialOfferPackageStructureExercise {
  const SpecialOfferPackageStructureExercise({
    required this.position,
    required this.label,
  });

  final int position;
  final String label;

  factory SpecialOfferPackageStructureExercise.fromResponse(Object? payload) {
    return SpecialOfferPackageStructureExercise(
      position: _requireInt(_requiredField(payload, 'position'), 'position'),
      label: _requireString(_requiredField(payload, 'label'), 'label'),
    );
  }
}

@immutable
class SpecialOfferPackageStructureLesson {
  const SpecialOfferPackageStructureLesson({
    required this.position,
    required this.label,
    required this.exercises,
    this.previewDescription,
  });

  final int position;
  final String label;
  final List<SpecialOfferPackageStructureExercise> exercises;
  final String? previewDescription;

  factory SpecialOfferPackageStructureLesson.fromResponse(Object? payload) {
    return SpecialOfferPackageStructureLesson(
      position: _requireInt(_requiredField(payload, 'position'), 'position'),
      label: _requireString(_requiredField(payload, 'label'), 'label'),
      previewDescription: _optionalString(
        _optionalField(payload, 'preview_description'),
        'preview_description',
      ),
      exercises: _requireList(_requiredField(payload, 'exercises'), 'exercises')
          .map(SpecialOfferPackageStructureExercise.fromResponse)
          .toList(growable: false),
    );
  }
}

@immutable
class SpecialOfferPackageStructureCourse {
  const SpecialOfferPackageStructureCourse({
    required this.coursePosition,
    required this.courseTitle,
    required this.lessons,
  });

  final int coursePosition;
  final String courseTitle;
  final List<SpecialOfferPackageStructureLesson> lessons;

  factory SpecialOfferPackageStructureCourse.fromResponse(Object? payload) {
    return SpecialOfferPackageStructureCourse(
      coursePosition: _requireInt(
        _requiredField(payload, 'course_position'),
        'course_position',
      ),
      courseTitle: _requireString(
        _requiredField(payload, 'course_title'),
        'course_title',
      ),
      lessons: _requireList(_requiredField(payload, 'lessons'), 'lessons')
          .map(SpecialOfferPackageStructureLesson.fromResponse)
          .toList(growable: false),
    );
  }
}

@immutable
class SpecialOfferPackageView {
  const SpecialOfferPackageView({
    required this.item,
    required this.metadata,
    required this.structureVisibility,
    required this.courses,
    required this.includedLessonCount,
    required this.includedExerciseCount,
    required this.totalDurationSeconds,
  });

  final DiscoverySpecialOfferItem item;
  final SpecialOfferPackageViewMetadata metadata;
  final SpecialOfferPackageStructureVisibility structureVisibility;
  final List<SpecialOfferPackageStructureCourse> courses;
  final int includedLessonCount;
  final int includedExerciseCount;
  final int? totalDurationSeconds;

  factory SpecialOfferPackageView.fromResponse(Object? payload) {
    return SpecialOfferPackageView(
      item: DiscoverySpecialOfferItem.fromResponse(
        _requiredField(payload, 'item'),
      ),
      metadata: SpecialOfferPackageViewMetadata.fromResponse(
        _requiredField(payload, 'metadata'),
      ),
      structureVisibility: SpecialOfferPackageStructureVisibility.fromResponse(
        _requiredField(payload, 'structure_visibility'),
        'structure_visibility',
      ),
      courses: _requireList(_requiredField(payload, 'courses'), 'courses')
          .map(SpecialOfferPackageStructureCourse.fromResponse)
          .toList(growable: false),
      includedLessonCount:
          _optionalInt(
            _optionalField(payload, 'included_lesson_count'),
            'included_lesson_count',
          ) ??
          0,
      includedExerciseCount:
          _optionalInt(
            _optionalField(payload, 'included_exercise_count'),
            'included_exercise_count',
          ) ??
          0,
      totalDurationSeconds: _optionalInt(
        _optionalField(payload, 'total_duration_seconds'),
        'total_duration_seconds',
      ),
    );
  }
}

@immutable
class SpecialOfferPackageViewMetadata {
  const SpecialOfferPackageViewMetadata({
    required this.projectionVersion,
    required this.projectionHash,
  });

  final String projectionVersion;
  final String projectionHash;

  factory SpecialOfferPackageViewMetadata.fromResponse(Object? payload) {
    return SpecialOfferPackageViewMetadata(
      projectionVersion: _requireString(
        _requiredField(payload, 'projection_version'),
        'projection_version',
      ),
      projectionHash: _requireString(
        _requiredField(payload, 'projection_hash'),
        'projection_hash',
      ),
    );
  }
}

class DiscoveryRepository {
  const DiscoveryRepository({required ApiClient client}) : _client = client;

  final ApiClient _client;

  Future<DiscoveryFeed> fetchFeed(DiscoveryFeedSurface surface) async {
    try {
      final response = await _client.raw.get<Object?>(
        '/api/discovery/feed',
        queryParameters: <String, Object?>{'surface': surface.backendValue},
      );
      return DiscoveryFeed.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<DiscoveryFeed> fetchCourseCatalogFeaturedPackages() async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.discoveryCourseCatalogFeaturedPackages,
      );
      return DiscoveryFeed.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<SpecialOfferPackageView> fetchSpecialOfferPackageView(
    String specialOfferId,
  ) async {
    try {
      final encoded = Uri.encodeComponent(specialOfferId.trim());
      final response = await _client.raw.get<Object?>(
        '/api/special-offers/$encoded/package-view',
      );
      return SpecialOfferPackageView.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }
}
