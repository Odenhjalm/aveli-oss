import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'family_attempt_test_fixtures.dart';
import 'family_flow_test_support.dart';

void main() {
  Future<FamilyHarness> mount(
    WidgetTester tester,
    FamilyFlowRepository repo, {
    bool direct = true,
  }) async {
    final h = FamilyHarness(repo, direct: direct, pushed: true);
    addTearDown(h.dispose);
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await h.mount(tester);
    return h;
  }

  final arrow = find.widgetWithIcon(IconButton, Icons.arrow_back_rounded);
  Future<void> openArrow(WidgetTester tester) async {
    await tester.tap(arrow);
    await tester.pumpAndSettle();
  }

  void noWrites(FamilyFlowRepository repo) {
    expect(repo.starts, isEmpty);
    expect(repo.submits, isEmpty);
    expect(repo.cancels, isEmpty);
  }

  for (final how in ['stay', 'escape', 'outside']) {
    testWidgets('explicit leave $how restores its own focus', (tester) async {
      final repo = FamilyFlowRepository();
      await mount(tester, repo);
      await tapFamily(tester, 'assessment-option-1');
      await tapFamily(tester, 'family-leave');
      if (how == 'stay') {
        await tapFamily(tester, 'family-leave-stay');
      } else if (how == 'escape') {
        await tester.sendKeyEvent(LogicalKeyboardKey.escape);
      } else {
        await tester.tapAt(const Offset(20, 500));
      }
      await tester.pumpAndSettle();
      expect(
        tester
            .widget<TextButton>(find.byKey(const ValueKey('family-leave')))
            .focusNode!
            .hasFocus,
        isTrue,
      );
      expect(
        tester.widget<RadioGroup<int>>(find.byType(RadioGroup<int>)).groupValue,
        1,
      );
      noWrites(repo);
    });
  }

  for (final count in [0, 1, 25]) {
    testWidgets(
      'app arrow confirms leave with $count answers and Stay retains buffer and focus',
      (tester) async {
        final repo = FamilyFlowRepository()
          ..onRead = (_) async => familyLifecycle(count: 25);
        await mount(tester, repo);
        for (var n = 0; n < count; n++) {
          await tapFamily(tester, 'assessment-option-1');
          if (n + 1 < count) await tapFamily(tester, 'assessment-next');
        }
        await openArrow(tester);
        expect(
          find.byKey(const ValueKey('family-leave-dialog')),
          findsOneWidget,
        );
        expect(find.text('Lämna provvyn?'), findsOneWidget);
        await tapFamily(tester, 'family-leave-stay');
        expect(find.byKey(const ValueKey('family-leave-dialog')), findsNothing);
        expect(
          tester
              .widget<RadioGroup<int>>(find.byType(RadioGroup<int>))
              .groupValue,
          count == 0 ? null : 1,
        );
        expect(tester.widget<IconButton>(arrow).focusNode!.hasFocus, isTrue);
        noWrites(repo);
      },
    );
  }

  for (final how in ['escape', 'outside']) {
    testWidgets(
      '$how dismisses leave dialog and preserves buffer and arrow focus',
      (tester) async {
        final repo = FamilyFlowRepository();
        await mount(tester, repo);
        await tapFamily(tester, 'assessment-option-1');
        await openArrow(tester);
        if (how == 'escape') {
          await tester.sendKeyEvent(LogicalKeyboardKey.escape);
        } else {
          await tester.tapAt(const Offset(20, 500));
        }
        await tester.pumpAndSettle();
        expect(find.byKey(const ValueKey('family-leave-dialog')), findsNothing);
        expect(
          tester
              .widget<RadioGroup<int>>(find.byType(RadioGroup<int>))
              .groupValue,
          1,
        );
        expect(tester.widget<IconButton>(arrow).focusNode!.hasFocus, isTrue);
        noWrites(repo);
      },
    );
  }

  testWidgets(
    'explicit leave shares the app-arrow dialog and confirming pops once without writes',
    (tester) async {
      final repo = FamilyFlowRepository();
      await mount(tester, repo);
      await tapFamily(tester, 'family-leave');
      expect(find.byKey(const ValueKey('family-leave-dialog')), findsOneWidget);
      final confirm = tester
          .widget<FilledButton>(
            find.byKey(const ValueKey('family-leave-confirm')),
          )
          .onPressed!;
      confirm();
      confirm();
      await tester.pumpAndSettle();
      expect(find.text('open-marker'), findsOneWidget);
      expect(find.text('home-marker'), findsNothing);
      noWrites(repo);
    },
  );

  testWidgets('two app-arrow callbacks create one dialog and one navigation', (
    tester,
  ) async {
    final repo = FamilyFlowRepository();
    await mount(tester, repo);
    final callback = tester.widget<IconButton>(arrow).onPressed!;
    callback();
    callback();
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('family-leave-dialog')), findsOneWidget);
    await tapFamily(tester, 'family-leave-confirm');
    expect(find.text('open-marker'), findsOneWidget);
    noWrites(repo);
  });

  testWidgets(
    'double cancel-confirm sends one command and never pops the assessment',
    (tester) async {
      final repo = FamilyFlowRepository();
      await mount(tester, repo);
      await tapFamily(tester, 'family-cancel');
      final confirm = tester
          .widget<FilledButton>(
            find.byKey(const ValueKey('family-cancel-confirm')),
          )
          .onPressed!;
      confirm();
      confirm();
      await tester.pumpAndSettle();
      expect(repo.cancels, hasLength(1));
      expect(find.byKey(const ValueKey('family-closure-at-1')), findsOneWidget);
      expect(find.text('open-marker'), findsNothing);
    },
  );

  testWidgets('cancel Keep does not submit, close or clear local answers', (
    tester,
  ) async {
    final repo = FamilyFlowRepository();
    await mount(tester, repo);
    await tapFamily(tester, 'assessment-option-1');
    await tapFamily(tester, 'family-cancel');
    expect(find.textContaining('24 timmar innan'), findsOneWidget);
    await tapFamily(tester, 'family-cancel-stay');
    expect(
      tester.widget<RadioGroup<int>>(find.byType(RadioGroup<int>)).groupValue,
      1,
    );
    noWrites(repo);
  });

  for (final choice in ['stay', 'confirm']) {
    testWidgets(
      'terminal submit while leave dialog is open preserves user $choice',
      (tester) async {
        final pending = Completer<FamilyAttemptLifecycle>();
        final repo = FamilyFlowRepository()
          ..onSubmit = (_, _) => pending.future;
        await mount(tester, repo);
        await answerFamily(tester, settleLast: false);
        await tester.tap(arrow);
        await tester.pump(const Duration(milliseconds: 300));
        expect(
          find.byKey(const ValueKey('family-leave-dialog')),
          findsOneWidget,
        );
        pending.complete(familyLifecycle(state: 'submitted', passed: true));
        await tester.pumpAndSettle();
        expect(
          find.byKey(const ValueKey('family-leave-dialog')),
          findsOneWidget,
        );
        await tapFamily(tester, 'family-leave-$choice');
        expect(repo.submits, hasLength(1));
        expect(repo.cancels, isEmpty);
        if (choice == 'stay') {
          expect(find.byKey(const ValueKey('diploma-issued')), findsOneWidget);
          await openArrow(tester);
          expect(
            find.byKey(const ValueKey('family-leave-dialog')),
            findsNothing,
          );
        }
        expect(find.text('open-marker'), findsOneWidget);
      },
    );
  }

  testWidgets(
    'unknown submit still requires leave confirmation with answers preserved',
    (tester) async {
      final repo = FamilyFlowRepository()
        ..onSubmit = (_, _) async => throw StateError('lost');
      await mount(tester, repo);
      await answerFamily(tester);
      await openArrow(tester);
      await tapFamily(tester, 'family-leave-stay');
      expect(
        find.byKey(const ValueKey('assessment-reload-result')),
        findsOneWidget,
      );
      expect(
        tester.widget<RadioGroup<int>>(find.byType(RadioGroup<int>)).groupValue,
        1,
      );
      expect(repo.submits, hasLength(1));
      expect(repo.cancels, isEmpty);
    },
  );

  testWidgets('unknown cancel still requires leave confirmation', (
    tester,
  ) async {
    final repo = FamilyFlowRepository()
      ..onCancel = (_, _) async => throw StateError('lost');
    await mount(tester, repo);
    await tapFamily(tester, 'family-cancel');
    await tapFamily(tester, 'family-cancel-confirm');
    await openArrow(tester);
    await tapFamily(tester, 'family-leave-confirm');
    expect(find.text('open-marker'), findsOneWidget);
    expect(repo.cancels, hasLength(1));
    expect(repo.submits, isEmpty);
  });

  for (final state in [
    'submitted',
    'aborted',
    'closed_legacy',
    'closed_retired',
  ]) {
    testWidgets('confirmed $state leaves without dialog or new command', (
      tester,
    ) async {
      final repo = FamilyFlowRepository()
        ..onRead = (_) async => familyLifecycle(state: state);
      await mount(tester, repo);
      await openArrow(tester);
      expect(find.byKey(const ValueKey('family-leave-dialog')), findsNothing);
      expect(find.text('open-marker'), findsOneWidget);
      noWrites(repo);
    });
  }

  testWidgets('intro leaves without open-attempt warning', (tester) async {
    final repo = FamilyFlowRepository();
    await mount(tester, repo, direct: false);
    await openArrow(tester);
    expect(find.byKey(const ValueKey('family-leave-dialog')), findsNothing);
    expect(find.text('open-marker'), findsOneWidget);
    noWrites(repo);
  });

  testWidgets(
    'unknown start has no confirmed open state and leaves without warning',
    (tester) async {
      final pending = Completer<FamilyAttemptLifecycle>();
      final repo = FamilyFlowRepository()..onStart = (_) => pending.future;
      await mount(tester, repo, direct: false);
      await acceptFamilyStart(tester, settle: false);
      await tester.tap(arrow);
      await tester.pump(const Duration(milliseconds: 350));
      pending.complete(familyLifecycle());
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('family-leave-dialog')), findsNothing);
      expect(find.text('open-marker'), findsOneWidget);
      expect(repo.starts, hasLength(1));
      expect(repo.cancels, isEmpty);
    },
  );

  testWidgets(
    'browser-style router pop stays plain navigation with no implicit mutation',
    (tester) async {
      final repo = FamilyFlowRepository();
      final h = await mount(tester, repo);
      await tapFamily(tester, 'assessment-option-1');
      h.router.pop();
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('family-leave-dialog')), findsNothing);
      expect(find.text('open-marker'), findsOneWidget);
      noWrites(repo);
    },
  );

  testWidgets(
    'missing leave-dialog catalog blocks app leave and offers safe recovery',
    (tester) async {
      final raw = familyAttemptFixture();
      raw['text_bundles'] = [
        for (final bundle in raw['text_bundles']! as List)
          {
            ...bundle as Map,
            'texts': {...bundle['texts'] as Map}
              ..remove('assessment.learner.attempt.leave_confirm.body'),
          },
      ];
      final repo = FamilyFlowRepository()
        ..onRead = (_) async => FamilyAttemptLifecycle.fromResponse(raw);
      await mount(tester, repo);
      await openArrow(tester);
      expect(find.text('open-marker'), findsNothing);
      expect(find.byKey(const ValueKey('family-leave-dialog')), findsNothing);
      expect(
        find.byKey(const ValueKey('assessment-reload-result')),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
      noWrites(repo);
    },
  );

  testWidgets(
    'missing recovery label after uncertain submit renders neutral recovery',
    (tester) async {
      final raw = familyAttemptFixture();
      raw['text_bundles'] = [
        for (final bundle in raw['text_bundles']! as List)
          {
            ...bundle as Map,
            'texts': {...bundle['texts'] as Map}
              ..remove('assessment.learner.result.reload'),
          },
      ];
      final repo = FamilyFlowRepository()
        ..onRead = (_) async => FamilyAttemptLifecycle.fromResponse(raw);
      repo.onSubmit = (_, _) async => throw StateError('lost');
      await mount(tester, repo);
      await answerFamily(tester);
      expect(find.byKey(const ValueKey('family-recovery')), findsOneWidget);
      expect(tester.takeException(), isNull);
      await openArrow(tester);
      expect(find.byKey(const ValueKey('family-leave-dialog')), findsOneWidget);
      await tapFamily(tester, 'family-leave-stay');
      expect(repo.submits, hasLength(1));
    },
  );
}
