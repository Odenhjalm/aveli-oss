import 'dart:io';

import 'package:aveli/domain/services/ai/gemini_client.dart';
import 'package:aveli/features/media_control_plane/admin/media_control_plane_providers.dart';
import 'package:aveli/mvp/api_client.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('frontend dangerous fallback literal kill-switch', () {
    testWidgets('AI renderer fails closed when runtime text is missing', (
      tester,
    ) async {
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Column(
              children: [
                GeminiClient.render({
                  'type': 'button',
                  'props': <String, dynamic>{},
                }),
                GeminiClient.render({
                  'type': 'text',
                  'props': <String, dynamic>{},
                }),
              ],
            ),
          ),
        ),
      );

      expect(find.byType(ElevatedButton), findsNothing);
      expect(find.text('OK'), findsNothing);
    });

    test('MVP summaries do not synthesize missing runtime labels', () {
      expect(CourseSummary.tryFromJson({'id': 'course-1'}), isNull);
      expect(ServiceSummary.tryFromJson({'id': 'service-1'}), isNull);
      expect(FeedActivity.tryFromJson({'id': 'feed-1'}), isNull);

      expect(
        CourseSummary.tryFromJson({'id': 'course-1', 'title': '  '}),
        isNull,
      );
      expect(
        ServiceSummary.tryFromJson({'id': 'service-1', 'title': '  '}),
        isNull,
      );
    });

    test('media control parser fails closed on missing labels', () {
      expect(
        () => MediaControlCapabilityState.fromJson({
          'id': 'capability-1',
          'status': 'ready',
        }),
        throwsFormatException,
      );
      expect(
        () => MediaControlActionState.fromJson({
          'id': 'action-1',
          'route': '/admin/media',
        }),
        throwsFormatException,
      );
      expect(
        () => MediaControlPlaneHealthState.fromJson({
          'status': 'ready',
          'access': 'admin_only',
          'workspace': 'media_control',
        }),
        throwsFormatException,
      );
    });

    test(
      'scoped runtime surfaces do not contain dangerous fallback patterns',
      () {
        final scopedFiles = <String>[
          'lib/domain/services/ai/gemini_client.dart',
          'lib/mvp/api_client.dart',
          'lib/mvp/widgets/mvp_home_page.dart',
          'lib/mvp/widgets/mvp_profile_page.dart',
          'lib/features/media_control_plane/admin/media_control_plane_providers.dart',
          'lib/features/media_control_plane/admin/media_control_dashboard.dart',
          'lib/features/community/presentation/teacher_profile_page.dart',
          'lib/features/community/presentation/home_page.dart',
          'lib/features/community/presentation/community_page.dart',
          'lib/features/messages/presentation/chat_page.dart',
          'lib/features/payments/presentation/subscribe_screen.dart',
          'lib/features/payments/presentation/paywall_prompt.dart',
          'lib/features/studio/presentation/teacher_home_page.dart',
          'lib/features/studio/presentation/course_editor_page.dart',
        ];
        final forbidden = <_ForbiddenPattern>[
          _ForbiddenPattern(RegExp(r'''\?\?\s*['"]OK['"]'''), 'OK fallback'),
          _ForbiddenPattern(RegExp('Untitled course'), 'untitled course copy'),
          _ForbiddenPattern(RegExp('Unnamed'), 'unnamed copy'),
          _ForbiddenPattern(
            RegExp(r'''\?\?\s*['"]unknown['"]'''),
            'unknown literal fallback',
          ),
          _ForbiddenPattern(
            RegExp(r'''\?\?\s*['"]Service['"]'''),
            'service literal fallback',
          ),
          _ForbiddenPattern(
            RegExp('Webhook confirmation timed out'),
            'English checkout timeout fallback',
          ),
          _ForbiddenPattern(
            RegExp('Direktmeddelande'),
            'chat title fallback literal',
          ),
          _ForbiddenPattern(
            RegExp(r'''replaceAll\('_', ' '\)'''),
            'enum prettifying through replaceAll',
          ),
          _ForbiddenPattern(
            RegExp(
              r'''display_name['"]\]\s+as\s+String\?\s*\?\?\s*['"][^'"]+['"]''',
            ),
            'display name literal fallback',
          ),
          _ForbiddenPattern(
            RegExp(r'''profile\?\.displayName\s*\?\?\s*['"]'''),
            'profile display name literal fallback',
          ),
          _ForbiddenPattern(
            RegExp(r'''m\['title'\]\s+as\s+String\?\s*\?\?\s*['"]'''),
            'meditation title literal fallback',
          ),
          _ForbiddenPattern(
            RegExp(r'''json\['title'\]\s+as\s+String\?\s*\?\?\s*['"]'''),
            'backend title literal fallback',
          ),
          _ForbiddenPattern(
            RegExp(r'''json\['label'\]\s+as\s+String\?\s*\?\?\s*['"]'''),
            'backend label literal fallback',
          ),
          _ForbiddenPattern(
            RegExp(r'''widget\.courseTitle\s*\?\?\s*['"]'''),
            'paywall course title literal fallback',
          ),
          _ForbiddenPattern(
            RegExp(r'''lastError\s*\?\?\s*['"]'''),
            'checkout error literal fallback',
          ),
          _ForbiddenPattern(
            RegExp(r'''trim\(\)\.isEmpty\s*\?\s*['"]'''),
            'empty backend title ternary fallback',
          ),
          _ForbiddenPattern(
            RegExp(r"split\('_'\)"),
            'enum prettifying through split',
          ),
        ];

        for (final path in scopedFiles) {
          final source = File(path).readAsStringSync();
          for (final pattern in forbidden) {
            expect(
              pattern.regExp.hasMatch(source),
              isFalse,
              reason: '$path contains ${pattern.reason}',
            );
          }
        }
      },
    );
  });
}

class _ForbiddenPattern {
  const _ForbiddenPattern(this.regExp, this.reason);

  final RegExp regExp;
  final String reason;
}
