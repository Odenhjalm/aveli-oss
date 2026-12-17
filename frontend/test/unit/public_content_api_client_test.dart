import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/api/public_content_api_client.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/paywall/data/native_payment_api.dart';

class _StubAdapter implements HttpClientAdapter {
  _StubAdapter(this._handler);

  final Future<ResponseBody> Function(RequestOptions options) _handler;

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future? cancelFuture,
  ) {
    return _handler(options);
  }
}

void main() {
  group('public content API client', () {
    test('allows only public assessment text and verification GETs', () async {
      final client = ApiClient(
        baseUrl: 'https://public.example.test',
        tokenStorage: const PublicContentTokenStorage(),
      );
      client.raw.interceptors.add(const PublicContentRequestGuard());
      final seen = <String>[];
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        expect(options.headers.containsKey('Authorization'), isFalse);
        seen.add(options.path);
        return ResponseBody.fromString('{}', 200);
      });
      for (final path in const [
        '/assessments/presentation-texts',
        '/credentials/verify/AV-SYNTHETIC-1',
      ]) {
        await client.raw.get<Object?>(
          path,
          options: Options(headers: {'Authorization': 'Bearer synthetic'}),
        );
        await expectLater(
          client.raw.post<Object?>(path),
          throwsA(isA<DioException>()),
        );
      }
      for (final path in const [
        '/assessments/presentation-texts/private',
        '/assessments/private/context',
        '/assessments/private/attempts',
        '/credentials',
        '/credentials/me',
        '/credentials/verify/',
        '/credentials/verify/number/private',
        '/operator/assessments',
      ]) {
        await expectLater(
          client.raw.get<Object?>(path),
          throwsA(isA<DioException>()),
        );
      }
      expect(seen, [
        '/assessments/presentation-texts',
        '/credentials/verify/AV-SYNTHETIC-1',
      ]);
    });

    test('uses production base URL and never attaches bearer tokens', () async {
      final container = ProviderContainer(
        overrides: [
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://studio.example.invalid',
              publicContentBaseUrl: 'https://studio.example.invalid',
              subscriptionsEnabled: true,
            ),
          ),
        ],
      );
      addTearDown(container.dispose);
      final client = container.read(publicContentApiClientProvider);
      expect(client.baseUrl, 'https://studio.example.invalid');

      client.raw.httpClientAdapter = _StubAdapter((options) async {
        expect(options.uri.host, 'studio.example.invalid');
        expect(options.headers.containsKey('Authorization'), isFalse);
        expect(options.headers.containsKey('authorization'), isFalse);
        return ResponseBody.fromString(
          jsonEncode({'items': const []}),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      });

      await client.raw.get<Object?>(
        '/courses',
        options: Options(headers: {'Authorization': 'Bearer should-not-leak'}),
      );
    });

    test(
      'rejects enrollment, lesson, entry-state, and payment paths',
      () async {
        final client = ApiClient(
          baseUrl: 'https://studio.example.invalid',
          tokenStorage: const PublicContentTokenStorage(),
        );
        var networkCalls = 0;
        client.raw.interceptors.add(const PublicContentRequestGuard());
        client.raw.httpClientAdapter = _StubAdapter((options) async {
          networkCalls += 1;
          return ResponseBody.fromString('{}', 200);
        });

        for (final path in const [
          '/courses/production-course-id/enroll',
          '/courses/lessons/production-lesson-id',
          '/entry-state',
          '/api/native-payments/prepare',
          '/api/native-payments/apple/verify',
        ]) {
          await expectLater(
            () => client.raw.get<Object?>(path),
            throwsA(
              isA<DioException>().having(
                (error) => error.response?.data.toString(),
                'detail',
                contains('public_content_client_disallowed_path'),
              ),
            ),
          );
        }

        expect(networkCalls, 0);
      },
    );

    test('allows production public course read projections only', () async {
      final client = ApiClient(
        baseUrl: 'https://studio.example.invalid',
        tokenStorage: const PublicContentTokenStorage(),
      );
      final seen = <String>[];
      client.raw.interceptors.add(const PublicContentRequestGuard());
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        seen.add(options.path);
        return ResponseBody.fromString(
          jsonEncode(
            options.path.startsWith('/courses/by-slug/')
                ? _courseDetailPayload('production-course')
                : _courseEntryViewPayload('production-course'),
          ),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      });

      await client.raw.get<Object?>('/courses/by-slug/production-course');
      await client.raw.get<Object?>('/courses/production-course/entry-view');

      for (final path in const [
        '/courses/by-slug/production-course/entry-view',
        '/courses/production-course/access',
        '/courses/production-course/enrollment',
        '/courses/production-course/enroll',
        '/courses/lessons/production-lesson',
      ]) {
        await expectLater(
          () => client.raw.get<Object?>(path),
          throwsA(
            isA<DioException>().having(
              (error) => error.response?.data.toString(),
              'detail',
              contains('public_content_client_disallowed_path'),
            ),
          ),
        );
      }

      expect(seen, [
        '/courses/by-slug/production-course',
        '/courses/production-course/entry-view',
      ]);
    });

    test(
      'public course providers use production client without sandbox reads',
      () async {
        final productionSeen = <String>[];
        final sandboxSeen = <String>[];
        final productionClient = ApiClient(
          baseUrl: 'https://studio.example.invalid',
          tokenStorage: const PublicContentTokenStorage(),
        );
        productionClient.raw.interceptors.add(
          const PublicContentRequestGuard(),
        );
        productionClient.raw.httpClientAdapter = _StubAdapter((options) async {
          productionSeen.add('${options.uri.host}${options.path}');
          if (options.path == '/courses/by-slug/production-course') {
            return ResponseBody.fromString(
              jsonEncode(_courseDetailPayload('production-course')),
              200,
              headers: {
                Headers.contentTypeHeader: ['application/json'],
              },
            );
          }
          if (options.path == '/courses/production-course/entry-view') {
            return ResponseBody.fromString(
              jsonEncode(_courseEntryViewPayload('production-course')),
              200,
              headers: {
                Headers.contentTypeHeader: ['application/json'],
              },
            );
          }
          return ResponseBody.fromString('Not Found', 404);
        });

        final sandboxClient = ApiClient(
          baseUrl: 'https://studio.example.invalid',
          tokenStorage: const PublicContentTokenStorage(),
        );
        sandboxClient.raw.httpClientAdapter = _StubAdapter((options) async {
          sandboxSeen.add('${options.uri.host}${options.path}');
          return ResponseBody.fromString('Not Found', 404);
        });

        final container = ProviderContainer(
          overrides: [
            apiClientProvider.overrideWithValue(sandboxClient),
            publicContentApiClientProvider.overrideWithValue(productionClient),
          ],
        );
        addTearDown(container.dispose);

        final detail = await container.read(
          courseDetailProvider('production-course').future,
        );
        final entryView = await container.read(
          publicCourseEntryViewProvider('production-course').future,
        );

        expect(detail.course.slug, 'production-course');
        expect(entryView.course.slug, 'production-course');
        expect(productionSeen, [
          'studio.example.invalid/courses/by-slug/production-course',
          'studio.example.invalid/courses/production-course/entry-view',
        ]);
        expect(sandboxSeen, isEmpty);
        expect(
          productionSeen.any(
            (path) =>
                path.contains('/enroll') ||
                path.contains('/enrollment') ||
                path.contains('/access') ||
                path.contains('/courses/lessons/'),
          ),
          isFalse,
        );
      },
    );

    test('keeps StoreKit prepare and verify on sandbox client', () async {
      final client = ApiClient(
        baseUrl: 'https://studio.example.invalid',
        tokenStorage: const PublicContentTokenStorage(),
      );
      final seen = <String>[];
      client.raw.httpClientAdapter = _StubAdapter((options) async {
        seen.add('${options.uri.host}${options.path}');
        if (options.path == '/api/native-payments/prepare') {
          return ResponseBody.fromString(
            jsonEncode({
              'product_key': 'membership_month',
              'provider_product_id': 'org.example.membership.monthly',
              'app_account_token': 'token',
            }),
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        }
        if (options.path == '/api/native-payments/apple/verify') {
          return ResponseBody.fromString(
            jsonEncode({
              'provider': 'apple_iap',
              'status': 'settled',
              'detail': 'settled',
              'settleable': true,
            }),
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        }
        return ResponseBody.fromString('Not Found', 404);
      });
      final api = NativePaymentApi(client);

      await api.prepareMembershipPurchase(
        interval: 'month',
        platform: NativePaymentPlatform.ios,
      );
      await api.verifyApplePurchase(
        NativeApplePurchaseEvidence(
          eventType: NativeApplePurchaseEventType.purchase,
          signedTransactionJws: 'signed-jws',
        ),
      );

      expect(seen, [
        'studio.example.invalid/api/native-payments/prepare',
        'studio.example.invalid/api/native-payments/apple/verify',
      ]);
    });
  });
}

Map<String, Object?> _courseDetailPayload(String slug) {
  return {
    'course': _coursePayload(slug),
    'lessons': const [
      {'id': 'lesson-1', 'lesson_title': 'Production Lesson', 'position': 1},
    ],
    'description': 'Production course detail',
  };
}

Map<String, Object?> _courseEntryViewPayload(String slug) {
  const pricing = {
    'price_amount_cents': 99000,
    'price_currency': 'sek',
    'formatted_price': '990 kr',
    'sellable': true,
  };
  return {
    'course': {
      'id': 'course-1',
      'slug': slug,
      'title': 'Production Course',
      'description': 'Production course entry display',
      'teacher_identity': null,
      'cover': null,
      'required_enrollment_source': 'purchase',
      'is_premium': true,
      ...pricing,
    },
    'lessons': const [
      {
        'id': 'lesson-1',
        'lesson_title': 'Production Lesson',
        'position': 1,
        'availability': {
          'state': 'locked',
          'can_open': false,
          'reason_code': 'not_enrolled',
          'reason_text': null,
          'next_unlock_at': null,
        },
        'progression': {
          'state': 'upcoming',
          'completed_at': null,
          'is_next_recommended': false,
          'is_optional': false,
        },
      },
    ],
    'access': const {
      'is_enrolled': false,
      'is_in_drip': false,
      'is_in_any_intro_drip': false,
      'can_enroll': false,
      'can_purchase': false,
    },
    'cta': const {
      'type': 'unavailable',
      'text_id': 'course.cta.unavailable',
      'enabled': false,
      'reason_code': 'auth_required',
      'reason_text': null,
      'price': pricing,
      'action': null,
    },
    'text_bundles': _courseTextBundles,
    'pricing': pricing,
  };
}

Map<String, Object?> _coursePayload(String slug) {
  return {
    'id': 'course-1',
    'slug': slug,
    'title': 'Production Course',
    'description': 'Production summary',
    'teacher': const {'user_id': 'teacher-1', 'display_name': 'Teacher'},
    'family': const {'id': 'family-1', 'name': 'Production Family'},
    'course_group_id': 'family-1',
    'group_position': 1,
    'cover_media_id': null,
    'cover': null,
    'price_amount_cents': 99000,
    'drip_enabled': false,
    'drip_interval_days': null,
    'required_enrollment_source': 'purchase',
    'enrollable': false,
    'purchasable': true,
  };
}

const List<Object?> _courseTextBundles = [
  {
    'bundle_id': 'course_cta.v1',
    'locale': 'sv-SE',
    'version': 'catalog_v1',
    'hash': 'sha256:test',
    'texts': {'course.cta.unavailable': 'Inte tillgänglig'},
  },
];
