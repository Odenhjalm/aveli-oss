import 'dart:async';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/widgets/brand_header.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import '../assessments/assessment_test_fixtures.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/studio/application/studio_assessment_providers.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_window_page.dart';
import 'package:aveli/features/studio/presentation/studio_diplomering_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

void main() {
  testWidgets('An existing review link preserves both course and exam', (
    tester,
  ) async {
    final router = GoRouter(
      initialLocation: '/teacher/editor/assessments/c-2?assessment_id=a-7',
      routes: [
        GoRoute(
          path: RoutePath.teacherEditorAssessments,
          redirect: redirectLegacyAssessmentWindow,
        ),
        GoRoute(
          path: RoutePath.studioDiplomering,
          builder: (_, state) => const SizedBox(),
        ),
      ],
    );
    addTearDown(router.dispose);
    await tester.pumpWidget(MaterialApp.router(routerConfig: router));
    await tester.pumpAndSettle();
    expect(router.state.uri.path, RoutePath.studioDiplomering);
    expect(router.state.uri.queryParameters, {
      'kurs': 'c-2',
      'assessment_id': 'a-7',
    });
  });

  testWidgets('The last course step and the final exam have separate workspaces', (
    tester,
  ) async {
    final router = GoRouter(
      initialLocation: RoutePath.studioDiplomering,
      routes: [
        GoRoute(
          path: RoutePath.studioDiplomering,
          builder: (_, state) {
            final q = state.uri.queryParameters;
            return StudioDiplomeringPage(
              familyId: q['utbildning'],
              courseId: q['kurs'],
              area: q['vy'],
            );
          },
        ),
      ],
    );
    addTearDown(router.dispose);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          brandLogoRenderInputProvider.overrideWith(
            (ref) => Completer<BrandLogoRenderInput>().future,
          ),
          authSessionScopeProvider.overrideWithValue(
            const AuthSessionScope.authenticated(userId: 't', generation: 1),
          ),
          assessmentPresentationTextsProvider.overrideWith(
            (ref) async => neutralAssessmentBundle(),
          ),
          studioCourseFamiliesProvider.overrideWith(
            (ref) async => [
              CourseFamilyStudio(
                id: 'f',
                name: 'Intuition',
                teacherId: 't',
                createdAt: DateTime(2026),
                courseCount: 2,
              ),
            ],
          ),
          studioDiplomaOverviewProvider.overrideWith((ref, id) async {
            expect(id, 'f');
            return const StudioDiplomaOverview(
              familyId: 'f',
              title: 'Intuition',
              emptyText: '',
              entries: [
                (
                  courseId: 'a',
                  title: 'Steg 1',
                  detail: ['Delprov saknas'],
                  familyEditor: false,
                ),
                (
                  courseId: 'b',
                  title: 'Steg 2',
                  detail: [],
                  familyEditor: false,
                ),
                (
                  courseId: 'b',
                  title: 'Slutprov och diplom',
                  detail: ['Utkast v1'],
                  familyEditor: true,
                ),
              ],
            );
          }),
          studioCourseAssessmentsProvider.overrideWith(
            (ref, id) async => throw StateError('test'),
          ),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Intuition'));
    await tester.pumpAndSettle();
    expect(find.text('Delprov saknas'), findsOneWidget);
    expect(find.text('Utkast v1'), findsOneWidget);
    for (final (name, area) in [
      ('Steg 2', StudioAssessmentArea.step),
      ('Slutprov och diplom', StudioAssessmentArea.family),
    ]) {
      await tester.tap(find.text(name));
      await tester.pumpAndSettle();
      final editor = tester.widget<StudioAssessmentWindow>(
        find.byType(StudioAssessmentWindow),
      );
      expect(editor.courseId, 'b');
      expect(editor.area, area);
      router.pop();
      await tester.pumpAndSettle();
    }
  });
}
