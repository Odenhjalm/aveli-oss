import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/public_content_api_client.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';

String _requireString(Object? value, String fieldName) {
  switch (value) {
    case final String text when text.trim().isNotEmpty:
      return text.trim();
    default:
      throw StateError('Missing required field: $fieldName');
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
      throw StateError('Invalid field type for $fieldName');
  }
}

List<Object?> _requireList(Object? value, String fieldName) {
  switch (value) {
    case final List items:
      return List<Object?>.unmodifiable(items);
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

Object? _field(Object? payload, String fieldName) {
  switch (payload) {
    case final Map<Object?, Object?> data when data.containsKey(fieldName):
      return data[fieldName];
    case final Map<Object?, Object?> _:
      throw StateError('Missing required field: $fieldName');
    default:
      throw StateError('Invalid landing payload for $fieldName');
  }
}

@immutable
class LandingTeacher {
  const LandingTeacher({
    required this.id,
    required this.displayName,
    required this.avatarUrl,
    required this.bio,
  });

  final String id;
  final String displayName;
  final String? avatarUrl;
  final String? bio;

  factory LandingTeacher.fromResponse(Object? payload) {
    return LandingTeacher(
      id: _requireString(_field(payload, 'id'), 'id'),
      displayName: _requireString(
        _field(payload, 'display_name'),
        'display_name',
      ),
      avatarUrl: _optionalString(_field(payload, 'avatar_url'), 'avatar_url'),
      bio: _optionalString(_field(payload, 'bio'), 'bio'),
    );
  }
}

@immutable
class LandingSection<T> {
  const LandingSection({required this.items});

  final List<T> items;

  bool get isEmpty => items.isEmpty;
}

LandingSection<T> _sectionFromResponse<T>(
  Object? payload,
  T Function(Object? payload) parseItem,
) {
  final items = _requireList(
    _field(payload, 'items'),
    'items',
  ).map(parseItem).toList(growable: false);
  return LandingSection<T>(items: items);
}

LandingSection<CourseSummary> landingCourseSectionFromResponse(
  Object? payload,
) {
  return _sectionFromResponse(payload, CourseSummary.fromResponse);
}

Future<LandingSection<T>> _fetchLandingSection<T>(
  Ref ref,
  String path,
  LandingSection<T> Function(Object? payload) parseSection, {
  Map<String, Object?> queryParameters = const <String, Object?>{},
}) async {
  final client = ref.watch(publicContentApiClientProvider);
  try {
    final response = await client.raw.get<Object?>(
      path,
      queryParameters: queryParameters,
    );
    return parseSection(response.data);
  } catch (error, stackTrace) {
    throw AppFailure.from(error, stackTrace);
  }
}

final introShowcaseCoursesProvider =
    FutureProvider<LandingSection<CourseSummary>>((ref) {
      return _fetchLandingSection(
        ref,
        '/landing/intro-courses',
        landingCourseSectionFromResponse,
      );
    });

final introCoursesProvider = FutureProvider<LandingSection<CourseSummary>>((
  ref,
) {
  return _fetchLandingSection(
    ref,
    '/landing/intro-courses',
    landingCourseSectionFromResponse,
    queryParameters: const <String, Object?>{'limit': 5},
  );
});

final popularCoursesProvider = FutureProvider<LandingSection<CourseSummary>>((
  ref,
) {
  return _fetchLandingSection(
    ref,
    '/landing/popular-courses',
    landingCourseSectionFromResponse,
  );
});

final teachersProvider = FutureProvider<LandingSection<LandingTeacher>>((ref) {
  return _fetchLandingSection(
    ref,
    '/landing/teachers',
    (payload) => _sectionFromResponse(payload, LandingTeacher.fromResponse),
  );
});
