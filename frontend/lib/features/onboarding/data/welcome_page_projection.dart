import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/shared/utils/course_cover_contract.dart';

const welcomePageV2ProjectionVersion = 'welcome_page_v2_projection_v1';

Object? _requiredField(Object? payload, String fieldName) {
  switch (payload) {
    case final Map data when data.containsKey(fieldName):
      return data[fieldName];
    case final Map _:
      throw StateError('Missing welcome-page field: $fieldName');
    default:
      throw StateError('Invalid welcome-page payload for $fieldName');
  }
}

Object? _optionalField(Object? payload, String fieldName) {
  switch (payload) {
    case final Map data when data.containsKey(fieldName):
      return data[fieldName];
    case final Map _:
      return null;
    default:
      throw StateError('Invalid welcome-page payload for $fieldName');
  }
}

String _requireString(Object? value, String fieldName) {
  switch (value) {
    case final String text when text.trim().isNotEmpty:
      return text.trim();
    default:
      throw StateError('Invalid welcome-page field: $fieldName');
  }
}

String _displayString(Object? value, String fieldName) {
  switch (value) {
    case final String text:
      return text.trim();
    default:
      throw StateError('Invalid welcome-page field: $fieldName');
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
      throw StateError('Invalid welcome-page field: $fieldName');
  }
}

bool _requireBool(Object? value, String fieldName) {
  switch (value) {
    case final bool flag:
      return flag;
    default:
      throw StateError('Invalid welcome-page field: $fieldName');
  }
}

List<Object?> _requireList(Object? value, String fieldName) {
  switch (value) {
    case final List items:
      return List<Object?>.unmodifiable(items);
    default:
      throw StateError('Invalid welcome-page field: $fieldName');
  }
}

Map<String, Object?> _optionalMap(Object? value, String fieldName) {
  switch (value) {
    case null:
      return const <String, Object?>{};
    case final Map data:
      return Map<String, Object?>.unmodifiable(
        data.map((key, value) => MapEntry(key.toString(), value)),
      );
    default:
      throw StateError('Invalid welcome-page field: $fieldName');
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
      throw StateError('Invalid welcome-page field: $fieldName');
  }
}

@immutable
class WelcomePageProjection {
  const WelcomePageProjection({
    required this.schemaVersion,
    required this.text,
    required this.introCourses,
    required this.specialOffer,
    required this.metadata,
  });

  final String schemaVersion;
  final WelcomePageText text;
  final WelcomeIntroCoursesProjection introCourses;
  final WelcomeSpecialOfferCard? specialOffer;
  final WelcomePageMetadata metadata;

  factory WelcomePageProjection.fromResponse(Map<String, dynamic> json) {
    final schemaVersion = _requireString(
      _requiredField(json, 'schema_version'),
      'schema_version',
    );
    if (schemaVersion != welcomePageV2ProjectionVersion) {
      throw StateError('Unsupported welcome-page schema_version');
    }
    return WelcomePageProjection(
      schemaVersion: schemaVersion,
      text: WelcomePageText.fromResponse(_requiredField(json, 'text')),
      introCourses: WelcomeIntroCoursesProjection.fromResponse(
        _requiredField(json, 'intro_courses'),
      ),
      specialOffer: switch (_requiredField(json, 'special_offer')) {
        null => null,
        final Object payload => WelcomeSpecialOfferCard.fromResponse(payload),
      },
      metadata: WelcomePageMetadata.fromResponse(
        _requiredField(json, 'metadata'),
      ),
    );
  }
}

@immutable
class WelcomePageText {
  const WelcomePageText({
    required this.header,
    required this.supporting,
    required this.membershipValueCards,
    required this.continueCta,
  });

  final String header;
  final String supporting;
  final List<WelcomePageTextCard> membershipValueCards;
  final String continueCta;

  factory WelcomePageText.fromResponse(Object? payload) {
    return WelcomePageText(
      header: _requireString(_requiredField(payload, 'header'), 'header'),
      supporting: _requireString(
        _requiredField(payload, 'supporting'),
        'supporting',
      ),
      membershipValueCards: _requireList(
        _requiredField(payload, 'membership_value_cards'),
        'membership_value_cards',
      ).map(WelcomePageTextCard.fromResponse).toList(growable: false),
      continueCta: _requireString(
        _requiredField(payload, 'continue_cta'),
        'continue_cta',
      ),
    );
  }
}

@immutable
class WelcomePageTextCard {
  const WelcomePageTextCard({required this.title, required this.body});

  final String title;
  final String body;

  factory WelcomePageTextCard.fromResponse(Object? payload) {
    return WelcomePageTextCard(
      title: _requireString(_requiredField(payload, 'title'), 'title'),
      body: _displayString(_requiredField(payload, 'body'), 'body'),
    );
  }
}

@immutable
class WelcomePageAction {
  const WelcomePageAction({
    required this.type,
    required this.label,
    required this.enabled,
    required this.destinationPath,
    required this.payload,
    required this.textId,
  });

  final String type;
  final String label;
  final bool enabled;
  final String? destinationPath;
  final Map<String, Object?> payload;
  final String? textId;

  factory WelcomePageAction.fromResponse(Object? payload) {
    return WelcomePageAction(
      type: _requireString(_requiredField(payload, 'type'), 'type'),
      label: _requireString(_requiredField(payload, 'label'), 'label'),
      enabled: _requireBool(_requiredField(payload, 'enabled'), 'enabled'),
      destinationPath: _optionalString(
        _requiredField(payload, 'destination_path'),
        'destination_path',
      ),
      payload: _optionalMap(_requiredField(payload, 'payload'), 'payload'),
      textId: _optionalString(_optionalField(payload, 'text_id'), 'text_id'),
    );
  }
}

@immutable
class WelcomeIntroCoursesProjection {
  const WelcomeIntroCoursesProjection({
    required this.state,
    required this.items,
  });

  final String state;
  final List<WelcomeIntroCourseCard> items;

  factory WelcomeIntroCoursesProjection.fromResponse(Object? payload) {
    return WelcomeIntroCoursesProjection(
      state: _requireString(_requiredField(payload, 'state'), 'state'),
      items: _requireList(
        _requiredField(payload, 'items'),
        'items',
      ).map(WelcomeIntroCourseCard.fromResponse).toList(growable: false),
    );
  }
}

@immutable
class WelcomeIntroCourseCard {
  const WelcomeIntroCourseCard({
    required this.courseId,
    required this.slug,
    required this.title,
    required this.description,
    required this.coverMediaId,
    required this.cover,
    required this.badgeLabel,
    required this.cta,
  });

  final String courseId;
  final String slug;
  final String title;
  final String description;
  final String? coverMediaId;
  final CourseCoverData? cover;
  final String badgeLabel;
  final WelcomePageAction cta;

  factory WelcomeIntroCourseCard.fromResponse(Object? payload) {
    return WelcomeIntroCourseCard(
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
      coverMediaId: _optionalString(
        _requiredField(payload, 'cover_media_id'),
        'cover_media_id',
      ),
      cover: _optionalCourseCover(_requiredField(payload, 'cover'), 'cover'),
      badgeLabel: _requireString(
        _requiredField(payload, 'badge_label'),
        'badge_label',
      ),
      cta: WelcomePageAction.fromResponse(_requiredField(payload, 'cta')),
    );
  }
}

@immutable
class WelcomeSpecialOfferCard {
  const WelcomeSpecialOfferCard({
    required this.specialOfferId,
    required this.title,
    required this.description,
    required this.formattedPrice,
    required this.image,
    required this.cta,
  });

  final String specialOfferId;
  final String title;
  final String description;
  final String? formattedPrice;
  final DiscoverySpecialOfferImage? image;
  final WelcomePageAction cta;

  factory WelcomeSpecialOfferCard.fromResponse(Object? payload) {
    return WelcomeSpecialOfferCard(
      specialOfferId: _requireString(
        _requiredField(payload, 'special_offer_id'),
        'special_offer_id',
      ),
      title: _requireString(_requiredField(payload, 'title'), 'title'),
      description: _requireString(
        _requiredField(payload, 'description'),
        'description',
      ),
      formattedPrice: _optionalString(
        _requiredField(payload, 'formatted_price'),
        'formatted_price',
      ),
      image: switch (_requiredField(payload, 'image')) {
        null => null,
        final Object image => DiscoverySpecialOfferImage.fromResponse(image),
      },
      cta: WelcomePageAction.fromResponse(_requiredField(payload, 'cta')),
    );
  }
}

@immutable
class WelcomePageMetadata {
  const WelcomePageMetadata({required this.projectionVersion});

  final String projectionVersion;

  factory WelcomePageMetadata.fromResponse(Object? payload) {
    return WelcomePageMetadata(
      projectionVersion: _requireString(
        _requiredField(payload, 'projection_version'),
        'projection_version',
      ),
    );
  }
}

class WelcomePageProjectionRepository {
  const WelcomePageProjectionRepository({required ApiClient client})
    : _client = client;

  final ApiClient _client;

  Future<WelcomePageProjection> fetchWelcomePageProjection() async {
    try {
      return await _client.get<WelcomePageProjection>(
        ApiPaths.authOnboardingWelcomePage,
        parser: WelcomePageProjection.fromResponse,
      );
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }
}

final welcomePageProjectionRepositoryProvider =
    Provider<WelcomePageProjectionRepository>((ref) {
      final client = ref.watch(apiClientProvider);
      return WelcomePageProjectionRepository(client: client);
    });

final welcomePageProjectionProvider = FutureProvider<WelcomePageProjection>((
  ref,
) {
  final repository = ref.watch(welcomePageProjectionRepositoryProvider);
  return repository.fetchWelcomePageProjection();
});
