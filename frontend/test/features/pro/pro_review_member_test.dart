import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/pro/operator/pro_operator_page.dart';
import 'package:aveli/features/pro/operator/pro_operator_providers.dart';
import 'package:aveli/features/pro/operator/pro_operator_repository.dart';

final _fixture =
    jsonDecode(
          File('test/fixtures/dpp_p03_pro_operator.json').readAsStringSync(),
        )
        as Map<String, dynamic>;

Map<String, Object?> envelope(String key, {bool entry = true}) {
  final data = jsonDecode(jsonEncode(_fixture[key])) as Map<String, dynamic>;
  if (key == 'queue' && entry) {
    (data['data'] as Map)['entry_presentation'] = {
      'label': 'Granska Pro-ansökningar',
    };
  }
  return {
    ...data,
    'text_bundles': [jsonDecode(jsonEncode(_fixture['bundle']))],
  };
}

typedef Reply = (Object?, int) Function(RequestOptions request);

class Harness {
  Harness(this.reply) {
    dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (request, handler) {
          requests.add(request);
          final (body, status) = reply(request);
          final response = Response<Object?>(
            requestOptions: request,
            data: body,
            statusCode: status,
          );
          if (status >= 400) {
            handler.reject(
              DioException(
                requestOptions: request,
                response: response,
                type: DioExceptionType.badResponse,
              ),
            );
          } else {
            handler.resolve(response);
          }
        },
      ),
    );
  }
  final Reply reply;
  final Dio dio = Dio(BaseOptions(baseUrl: 'https://synthetic.invalid'));
  final requests = <RequestOptions>[];
}

Future<void> mount(WidgetTester tester, Harness h, Widget home) async {
  tester.view.physicalSize = const Size(1200, 1400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authSessionScopeProvider.overrideWithValue(
          const AuthSessionScope.authenticated(
            userId: 'teacher',
            generation: 1,
          ),
        ),
        proOperatorRepositoryProvider.overrideWithValue(
          ProOperatorRepository(h.dio),
        ),
      ],
      child: MaterialApp(home: home),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('The way in shows the server label only when the queue answers', (
    tester,
  ) async {
    await mount(
      tester,
      Harness((r) => (envelope('queue'), 200)),
      const Scaffold(body: ProReviewEntry()),
    );
    expect(find.text('Granska Pro-ansökningar'), findsOneWidget);
    expect(find.byKey(const ValueKey('pro-review-entry')), findsOneWidget);
  });

  for (final (name, reply) in <(String, Reply)>[
    ('a dark group', (r) => (null, 410)),
    (
      'a member without basis',
      (r) => (
        {
          'detail': {
            'code': 'pro_reviewer_not_authorized',
            'facts': <String, Object?>{},
            'message': 'Du har inte behörighet.',
          },
        },
        403,
      ),
    ),
    ('an older server', (r) => (envelope('queue', entry: false), 200)),
  ]) {
    testWidgets('The way in renders nothing for $name', (tester) async {
      await mount(
        tester,
        Harness(reply),
        const Scaffold(body: ProReviewEntry()),
      );
      expect(find.byKey(const ValueKey('pro-review-entry')), findsNothing);
      expect(find.byType(TextButton), findsNothing);
    });
  }

  testWidgets(
    'A teacher or diploma holder reviews applications without the admin shell or accounts',
    (tester) async {
      final h = Harness((r) {
        if (r.path == '/operator/pro/applications') {
          return (envelope('queue'), 200);
        }
        if (r.path == '/operator/pro/applications/app-1') {
          return (envelope('review'), 200);
        }
        return (null, 404);
      });
      await mount(tester, h, const ProOperatorPage(memberReviewer: true));
      expect(find.byKey(const ValueKey('pro-review-member')), findsOneWidget);
      expect(find.text('Granska Pro-ansökningar'), findsOneWidget);
      expect(find.text('Alex Exempel (testdata)'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('pro-operator-accounts-tab')),
        findsNothing,
      );
      await tester.tap(find.byKey(const ValueKey('pro-queue-app-1')));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('pro-action-approve')), findsOneWidget);
      expect(find.byKey(const ValueKey('pro-open-account')), findsNothing);
      expect(h.requests.any((r) => r.path.contains('/accounts')), isFalse);
    },
  );
}
