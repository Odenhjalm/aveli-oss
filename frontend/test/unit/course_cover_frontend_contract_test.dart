import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  group('course cover frontend contract', () {
    test('rendering surfaces do not reference legacy authorities', () {
      for (final path in _courseCoverRenderingPaths) {
        final source = File(path).readAsStringSync();

        expect(
          source,
          isNot(contains('resolved_cover_url')),
          reason: '$path must not consume legacy resolved_cover_url',
        );
        expect(
          source,
          isNot(contains('resolvedCoverUrl')),
          reason: '$path must not consume legacy resolvedCoverUrl',
        );
        expect(
          source,
          isNot(contains('cover_url')),
          reason: '$path must not consume legacy cover_url',
        );
      }
    });

    test('active course cover paths do not construct storage URLs', () {
      for (final path in _activeCourseCoverConsumerPaths) {
        final source = File(path).readAsStringSync();

        expect(
          source,
          isNot(contains('media/derived')),
          reason: '$path must not construct storage object paths',
        );
        expect(
          source,
          isNot(contains('media/source')),
          reason: '$path must not construct storage object paths',
        );
        expect(
          source,
          isNot(contains('storage/v1')),
          reason: '$path must not construct Supabase storage URLs',
        );
      }
    });

    test('frontend parsers do not own legacy cover authority rejection', () {
      for (final path in _courseCoverParserPaths) {
        final source = File(path).readAsStringSync();

        expect(source, isNot(contains('_legacyCourseCoverFields')));
        expect(source, isNot(contains('Invalid course cover field')));
        expect(source, contains('CourseSummary.fromResponse'));
      }
    });

    test('course surfaces read only the canonical cover resolved URL', () {
      expect(
        File(
          'lib/features/courses/presentation/course_catalog_page.dart',
        ).readAsStringSync(),
        contains('courseCoverResolvedUrl(course.cover)'),
      );
      expect(
        File(
          'lib/features/courses/presentation/course_page.dart',
        ).readAsStringSync(),
        contains('cover.url'),
      );
      expect(
        File(
          'lib/shared/widgets/courses_showcase_section.dart',
        ).readAsStringSync(),
        contains('courseCoverResolvedUrl(course.cover)'),
      );
      expect(
        File('lib/shared/widgets/courses_grid.dart').readAsStringSync(),
        contains('courseCoverResolvedUrl(c.cover)'),
      );
    });

    test('landing providers read the canonical landing discovery edge', () {
      final source = File(
        'lib/features/landing/application/landing_providers.dart',
      ).readAsStringSync();

      expect(source, contains('publicContentApiClientProvider'));
      expect(source, isNot(contains('ref.watch(apiClientProvider)')));
      expect(source, contains('introShowcaseCoursesProvider'));
      expect(source, contains('/landing/popular-courses'));
      expect(source, contains('/landing/intro-courses'));
      expect(source, contains('CourseSummary.fromResponse'));
      expect(source, contains('landingCourseSectionFromResponse'));
      expect(source, isNot(contains('_unsupportedLandingRuntime')));
      expect(source, isNot(contains('Landing edge is inert')));
    });

    test(
      'landing intro providers keep showcase uncapped and modal bounded',
      () {
        final source = File(
          'lib/features/landing/application/landing_providers.dart',
        ).readAsStringSync();
        final showcaseStart = source.indexOf(
          'final introShowcaseCoursesProvider',
        );
        final modalStart = source.indexOf('final introCoursesProvider');
        final popularStart = source.indexOf('final popularCoursesProvider');

        expect(showcaseStart, greaterThanOrEqualTo(0));
        expect(modalStart, greaterThan(showcaseStart));
        expect(popularStart, greaterThan(modalStart));

        final showcaseSource = source.substring(showcaseStart, modalStart);
        final modalSource = source.substring(modalStart, popularStart);

        expect(showcaseSource, contains('/landing/intro-courses'));
        expect(showcaseSource, isNot(contains('queryParameters')));
        expect(modalSource, contains('/landing/intro-courses'));
        expect(
          modalSource,
          contains("queryParameters: const <String, Object?>{'limit': 5}"),
        );
      },
    );

    test('showcase maps course summaries without alternate cover fields', () {
      final source = File(
        'lib/shared/widgets/courses_showcase_section.dart',
      ).readAsStringSync();

      expect(source, isNot(contains('LandingCourseCard')));
      expect(source, isNot(contains('resolvedCoverUrl')));
    });
  });
}

const _activeCourseCoverConsumerPaths = <String>[
  'lib/features/courses/data/courses_repository.dart',
  'lib/features/courses/presentation/course_catalog_page.dart',
  'lib/features/courses/presentation/course_page.dart',
  'lib/features/landing/application/landing_providers.dart',
  'lib/shared/utils/course_cover_contract.dart',
  'lib/shared/widgets/courses_grid.dart',
  'lib/shared/widgets/courses_showcase_section.dart',
];

const _courseCoverParserPaths = <String>[
  'lib/features/courses/data/courses_repository.dart',
];

const _courseCoverRenderingPaths = <String>[
  'lib/features/courses/presentation/course_catalog_page.dart',
  'lib/features/courses/presentation/course_page.dart',
  'lib/shared/widgets/courses_grid.dart',
  'lib/shared/widgets/courses_showcase_section.dart',
];
