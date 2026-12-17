import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/classrooms/application/automatic_mask_owner_trial_binding.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_video_effects_controls.dart';
import '../unit/automatic_mask_owner_trial_test.dart'
    show TrialRig, trialClassroom;

void main() {
  Future<void> mount(
    WidgetTester tester,
    TrialRig rig, {
    bool disabled = false,
  }) async {
    await rig.controller.initialize();
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          automaticMaskOwnerTrialControllerProvider(
            trialClassroom,
          ).overrideWith((ref) => rig.controller),
        ],
        child: MaterialApp(
          home: Scaffold(
            body: AutomaticMaskOwnerTrialControls(
              classroomId: trialClassroom,
              disabled: disabled,
            ),
          ),
        ),
      ),
    );
  }

  testWidgets('absent authority renders no candidate choice', (tester) async {
    final rig = TrialRig(available: false);
    await mount(tester, rig);
    expect(
      find.byKey(const ValueKey('automatic-mask-owner-trial-toggle')),
      findsNothing,
    );
  });

  testWidgets('owner sees Swedish choice and can return to standard', (
    tester,
  ) async {
    final rig = TrialRig();
    await mount(tester, rig);
    expect(find.text('Automatisk föremålsmask – ägarprov'), findsOneWidget);
    await tester.tap(find.text('Prova automatisk föremålsmask'));
    await tester.pumpAndSettle();
    expect(find.text('Återgå till vanlig bakgrundseffekt'), findsOneWidget);
    expect(rig.events, contains('candidate'));
    await tester.tap(find.text('Återgå till vanlig bakgrundseffekt'));
    await tester.pumpAndSettle();
    expect(rig.store.current, isNull);
    expect(rig.events, contains('standard'));
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('other effect operation disables owner selection', (
    tester,
  ) async {
    final rig = TrialRig();
    await mount(tester, rig, disabled: true);
    final button = tester.widget<TextButton>(
      find.byKey(const ValueKey('automatic-mask-owner-trial-toggle')),
    );
    expect(button.onPressed, isNull);
    expect(rig.events, ['authority']);
  });
}
