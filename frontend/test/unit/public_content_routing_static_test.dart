import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  group('public content routing authority', () {
    test('approved public providers use the public content client', () {
      final renderInputs = File(
        'lib/shared/data/app_render_inputs_repository.dart',
      ).readAsStringSync();
      final landing = File(
        'lib/features/landing/application/landing_providers.dart',
      ).readAsStringSync();
      final discovery = File(
        'lib/features/discovery/application/discovery_providers.dart',
      ).readAsStringSync();
      final courseProviders = File(
        'lib/features/courses/application/course_providers.dart',
      ).readAsStringSync();
      final teacherProviders = File(
        'lib/features/teacher_identity/application/teacher_identity_providers.dart',
      ).readAsStringSync();

      expect(renderInputs, contains('publicContentApiClientProvider'));
      expect(landing, contains('publicContentApiClientProvider'));
      expect(discovery, contains('publicContentApiClientProvider'));
      expect(
        courseProviders,
        contains('publicCourseCatalogRepositoryProvider'),
      );
      expect(courseProviders, contains('publicCourseEntryViewProvider'));
      expect(
        teacherProviders,
        contains('publicTeacherIdentityRepositoryProvider'),
      );
    });

    test('authenticated learner authority remains on the sandbox client', () {
      final courseProviders = File(
        'lib/features/courses/application/course_providers.dart',
      ).readAsStringSync();
      final entryState = File(
        'lib/features/auth/data/entry_state_repository.dart',
      ).readAsStringSync();
      final authRepository = File(
        'lib/api/auth_repository.dart',
      ).readAsStringSync();
      final nativePayments = File(
        'lib/features/paywall/data/native_payment_api.dart',
      ).readAsStringSync();

      final courseEntryBlock = _providerBlock(
        courseProviders,
        'final courseEntryViewProvider',
      );
      final publicCourseEntryBlock = _providerBlock(
        courseProviders,
        'final publicCourseEntryViewProvider',
      );
      final courseDetailBlock = _providerBlock(
        courseProviders,
        'final courseDetailProvider',
      );
      final lessonBlock = _providerBlock(
        courseProviders,
        'final lessonDetailProvider',
      );
      final enrollBlock = _classBlock(
        courseProviders,
        'class EnrollController',
      );

      expect(
        courseDetailBlock,
        contains('publicCourseCatalogRepositoryProvider'),
      );
      expect(
        publicCourseEntryBlock,
        contains('publicCourseCatalogRepositoryProvider'),
      );
      expect(courseEntryBlock, contains('coursesRepositoryProvider'));
      expect(lessonBlock, contains('coursesRepositoryProvider'));
      expect(enrollBlock, contains('coursesRepositoryProvider'));
      expect(entryState, contains('ref.watch(apiClientProvider)'));
      expect(authRepository, contains('baseUrl: config.apiBaseUrl'));
      expect(nativePayments, contains('ref.watch(apiClientProvider)'));
      expect(nativePayments, isNot(contains('publicContentApiClientProvider')));
    });

    test('package view follows the signed-in member to the auth client', () {
      final discovery = File(
        'lib/features/discovery/application/discovery_providers.dart',
      ).readAsStringSync();

      final repositoryBlock = _providerBlock(
        discovery,
        'final specialOfferPackageViewRepositoryProvider',
      );
      final packageViewBlock = _providerBlock(
        discovery,
        'final specialOfferPackageViewProvider',
      );

      expect(repositoryBlock, contains('hasStoredToken'));
      expect(repositoryBlock, contains('ref.watch(apiClientProvider)'));
      expect(repositoryBlock, contains('discoveryRepositoryProvider'));
      expect(
        packageViewBlock,
        contains('specialOfferPackageViewRepositoryProvider'),
      );
    });
  });
}

String _providerBlock(String source, String marker) {
  final start = source.indexOf(marker);
  expect(start, isNonNegative, reason: marker);
  final nextProvider = source.indexOf('\nfinal ', start + marker.length);
  return source.substring(
    start,
    nextProvider == -1 ? source.length : nextProvider,
  );
}

String _classBlock(String source, String marker) {
  final start = source.indexOf(marker);
  expect(start, isNonNegative, reason: marker);
  final nextProvider = source.indexOf('\nfinal ', start + marker.length);
  return source.substring(
    start,
    nextProvider == -1 ? source.length : nextProvider,
  );
}
