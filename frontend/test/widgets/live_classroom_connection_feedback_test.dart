import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/core/runtime/live_classroom_runtime_activation.dart';
import 'package:aveli/features/classrooms/application/live_classroom_learner_subscribe_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_reconnect_session_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/live_classroom_learner_subscribe_boundary.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_connection_feedback.dart';

void main() {
  test(
    'connection state model separates passive and action-required states',
    () {
      for (final audience in LiveClassroomConnectionFeedbackAudience.values) {
        final reconnecting = _presentation(
          audience: audience,
          phase: LiveClassroomReconnectPhase.reconnecting,
        );
        final restoring = _presentation(
          audience: audience,
          phase: LiveClassroomReconnectPhase.restoring,
        );
        final restored = _presentation(
          audience: audience,
          phase: LiveClassroomReconnectPhase.restored,
        );
        final failed = _presentation(
          audience: audience,
          phase: LiveClassroomReconnectPhase.failed,
        );

        expect(reconnecting, isNotNull);
        expect(reconnecting!.actionRequired, isFalse);
        expect(restoring, isNotNull);
        expect(restoring!.actionRequired, isFalse);
        expect(restored, isNotNull);
        expect(restored!.actionRequired, isFalse);
        expect(failed, isNotNull);
        switch (audience) {
          case LiveClassroomConnectionFeedbackAudience.teacher:
            expect(failed!.actionRequired, isTrue);
            expect(failed.message, contains('Ladda om sidan'));
          case LiveClassroomConnectionFeedbackAudience.learner:
            expect(failed!.actionRequired, isFalse);
            expect(failed.message, isNot(contains('Ladda om')));
            expect(failed.message, isNot(contains('Gå in i klassrummet')));
        }

        final displaced = _presentation(
          audience: audience,
          phase: LiveClassroomReconnectPhase.displaced,
        );
        expect(displaced, isNotNull);
        expect(displaced!.actionRequired, isFalse);
        expect(displaced.message, isNot(contains('Ladda om')));

        for (final phase in const [
          LiveClassroomReconnectPhase.idle,
          LiveClassroomReconnectPhase.monitoring,
          LiveClassroomReconnectPhase.disposed,
        ]) {
          expect(_presentation(audience: audience, phase: phase), isNull);
        }
      }
    },
  );

  test('connection copy contains no implementation terminology', () {
    const forbidden = [
      'livekit',
      'transport',
      'provider',
      'token',
      'track',
      'socket',
      'retry',
      'exception',
      'runtime',
    ];

    for (final audience in LiveClassroomConnectionFeedbackAudience.values) {
      for (final phase in const [
        LiveClassroomReconnectPhase.reconnecting,
        LiveClassroomReconnectPhase.restoring,
        LiveClassroomReconnectPhase.restored,
        LiveClassroomReconnectPhase.failed,
      ]) {
        final presentation = _presentation(audience: audience, phase: phase)!;
        final copy = '${presentation.title} ${presentation.message}'
            .toLowerCase();
        for (final term in forbidden) {
          expect(copy, isNot(contains(term)), reason: '$phase contains $term');
        }
      }
    }
  });

  testWidgets('teacher and learner receive calm reconnect feedback', (
    tester,
  ) async {
    for (final audience in LiveClassroomConnectionFeedbackAudience.values) {
      await tester.pumpWidget(
        _host(
          LiveClassroomConnectionFeedbackSurface(
            key: ValueKey<String>('surface-${audience.name}'),
            state: _state(
              audience: audience,
              phase: LiveClassroomReconnectPhase.reconnecting,
            ),
            audience: audience,
          ),
        ),
      );

      final feedbackKey = switch (audience) {
        LiveClassroomConnectionFeedbackAudience.teacher =>
          liveClassroomTeacherConnectionFeedbackKey,
        LiveClassroomConnectionFeedbackAudience.learner =>
          liveClassroomLearnerConnectionFeedbackKey,
      };
      expect(find.byKey(feedbackKey), findsOneWidget);
      expect(find.text('Kontakten med klassrummet återställs'), findsOneWidget);
      expect(
        find.textContaining('du kommer tillbaka automatiskt'),
        findsOneWidget,
      );
      expect(find.byType(ElevatedButton), findsNothing);
      expect(find.byType(FilledButton), findsNothing);
      final status = tester
          .widgetList<Semantics>(find.byType(Semantics))
          .where(
            (widget) =>
                widget.properties.role == SemanticsRole.status &&
                widget.properties.label?.startsWith(
                      'Kontakten med klassrummet återställs.',
                    ) ==
                    true,
          );
      expect(status, hasLength(1));
    }
  });

  testWidgets('teacher and learner surfaces consume existing reconnect state', (
    tester,
  ) async {
    final teacherController = _controller(
      role: LiveClassroomReconnectRole.teacher,
    );
    final learnerController = _controller(
      role: LiveClassroomReconnectRole.learner,
    );
    await teacherController.observeTransportState(
      previous: _transportState(LiveClassroomTransportPhase.connected),
      next: _transportState(LiveClassroomTransportPhase.reconnecting),
    );
    await learnerController.observeTransportState(
      previous: _transportState(LiveClassroomTransportPhase.connected),
      next: _transportState(LiveClassroomTransportPhase.reconnecting),
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          liveClassroomRuntimeActivationProvider.overrideWithValue(true),
          liveClassroomTeacherReconnectSessionControllerProvider(
            'classroom-1',
          ).overrideWith((ref) => teacherController),
          liveClassroomLearnerReconnectSessionControllerProvider(
            'classroom-1',
          ).overrideWith((ref) => learnerController),
        ],
        child: const MaterialApp(
          home: Scaffold(
            body: Column(
              children: [
                LiveClassroomConnectionFeedback(
                  classroomId: 'classroom-1',
                  audience: LiveClassroomConnectionFeedbackAudience.teacher,
                ),
                LiveClassroomConnectionFeedback(
                  classroomId: 'classroom-1',
                  audience: LiveClassroomConnectionFeedbackAudience.learner,
                ),
              ],
            ),
          ),
        ),
      ),
    );

    expect(
      find.byKey(liveClassroomTeacherConnectionFeedbackKey),
      findsOneWidget,
    );
    expect(
      find.byKey(liveClassroomLearnerConnectionFeedbackKey),
      findsOneWidget,
    );
    expect(find.text('Kontakten med klassrummet återställs'), findsNWidgets(2));
  });

  testWidgets('recovered feedback disappears when it is no longer useful', (
    tester,
  ) async {
    await tester.pumpWidget(
      _host(
        LiveClassroomConnectionFeedbackSurface(
          state: _state(
            audience: LiveClassroomConnectionFeedbackAudience.teacher,
            phase: LiveClassroomReconnectPhase.restored,
          ),
          audience: LiveClassroomConnectionFeedbackAudience.teacher,
          recoveredVisibleDuration: const Duration(milliseconds: 40),
        ),
      ),
    );

    expect(
      find.byKey(liveClassroomTeacherConnectionFeedbackKey),
      findsOneWidget,
    );
    expect(find.text('Du är tillbaka'), findsOneWidget);
    expect(find.text('Du kan fortsätta undervisa.'), findsOneWidget);

    await tester.pump(const Duration(milliseconds: 41));

    expect(find.byKey(liveClassroomTeacherConnectionFeedbackKey), findsNothing);
    expect(find.text('Du är tillbaka'), findsNothing);
  });

  testWidgets('is not called back before picture and sound are', (
    tester,
  ) async {
    Future<void> show(
      LiveClassroomConnectionFeedbackAudience audience, {
      required bool mediaIsBack,
    }) => tester.pumpWidget(
      _host(
        LiveClassroomConnectionFeedbackSurface(
          key: ValueKey<String>(audience.name),
          state: _state(
            audience: audience,
            phase: LiveClassroomReconnectPhase.restored,
          ),
          audience: audience,
          mediaIsBack: mediaIsBack,
          recoveredVisibleDuration: const Duration(seconds: 4),
        ),
      ),
    );

    for (final audience in LiveClassroomConnectionFeedbackAudience.values) {
      await show(audience, mediaIsBack: false);
      expect(find.text('Du är nästan tillbaka'), findsOneWidget);
      expect(find.text('Du är tillbaka'), findsNothing);

      await tester.pump(const Duration(seconds: 3));
      await show(audience, mediaIsBack: true);
      expect(find.text('Du är tillbaka'), findsOneWidget);
      await tester.pump(const Duration(seconds: 3));
      expect(find.text('Du är tillbaka'), findsOneWidget);
      await tester.pump(const Duration(seconds: 2));
      expect(find.text('Du är tillbaka'), findsNothing);
    }
  });

  testWidgets('says nothing at all if they do not come', (tester) async {
    Future<void> show({required bool mediaIsBack}) => tester.pumpWidget(
      _host(
        LiveClassroomConnectionFeedbackSurface(
          state: _state(
            audience: LiveClassroomConnectionFeedbackAudience.learner,
            phase: LiveClassroomReconnectPhase.restored,
          ),
          audience: LiveClassroomConnectionFeedbackAudience.learner,
          mediaIsBack: mediaIsBack,
        ),
      ),
    );

    await show(mediaIsBack: false);
    await tester.pump(const Duration(seconds: 5));
    expect(find.byKey(liveClassroomLearnerConnectionFeedbackKey), findsNothing);

    await show(mediaIsBack: true);
    expect(find.byKey(liveClassroomLearnerConnectionFeedbackKey), findsNothing);
  });

  for (final mediaIsBack in [false, true]) {
    testWidgets(
      'the mounted bands ask whether the media is back: $mediaIsBack',
      (tester) async {
        final controllers = [
          for (final role in LiveClassroomReconnectRole.values)
            _controller(role: role),
        ];
        for (final controller in controllers) {
          await controller.observeTransportState(
            previous: _transportState(LiveClassroomTransportPhase.reconnecting),
            next: _transportState(LiveClassroomTransportPhase.connected),
          );
          expect(controller.state.phase, LiveClassroomReconnectPhase.restored);
        }

        await tester.pumpWidget(
          ProviderScope(
            overrides: [
              liveClassroomRuntimeActivationProvider.overrideWithValue(true),
              liveClassroomTeacherReconnectSessionControllerProvider(
                'classroom-1',
              ).overrideWith((ref) => controllers[0]),
              liveClassroomLearnerReconnectSessionControllerProvider(
                'classroom-1',
              ).overrideWith((ref) => controllers[1]),
              liveClassroomTeacherMediaIsBackProvider(
                'classroom-1',
              ).overrideWithValue(mediaIsBack),
              liveClassroomLearnerMediaIsBackProvider(
                'classroom-1',
              ).overrideWithValue(mediaIsBack),
            ],
            child: const MaterialApp(
              home: Scaffold(
                body: Column(
                  children: [
                    LiveClassroomConnectionFeedback(
                      classroomId: 'classroom-1',
                      audience: LiveClassroomConnectionFeedbackAudience.teacher,
                    ),
                    LiveClassroomConnectionFeedback(
                      classroomId: 'classroom-1',
                      audience: LiveClassroomConnectionFeedbackAudience.learner,
                    ),
                  ],
                ),
              ),
            ),
          ),
        );

        expect(
          find.text(mediaIsBack ? 'Du är tillbaka' : 'Du är nästan tillbaka'),
          findsNWidgets(2),
        );
        await tester.pump(const Duration(seconds: 5));
      },
    );
  }

  for (final kind in LiveClassroomRemoteTrackKind.values) {
    test(
      'the learner is back with the first ${kind.name} of the teacher',
      () async {
        final subscribe = _Subscribe();
        final container = ProviderContainer(
          overrides: [
            liveClassroomLearnerSubscribeControllerProvider(
              'classroom-1',
            ).overrideWith((ref) => subscribe),
          ],
        );
        bool isBack() => container.read(
          liveClassroomLearnerMediaIsBackProvider('classroom-1'),
        );

        subscribe.put(const LiveClassroomLearnerSubscribeState.initial());
        expect(isBack(), isFalse);

        subscribe.put(
          const LiveClassroomLearnerSubscribeState<
                livekit.RemoteVideoTrack,
                livekit.RemoteAudioTrack
              >.initial()
              .copyWith(
                remoteVideoTrack: kind == LiveClassroomRemoteTrackKind.video
                    ? _remote<livekit.RemoteVideoTrack>(_Video())
                    : null,
                remoteAudioTrack: kind == LiveClassroomRemoteTrackKind.audio
                    ? _remote<livekit.RemoteAudioTrack>(_Audio())
                    : null,
              ),
        );
        expect(isBack(), isTrue);

        await subscribe.disposeSubscribe();
        container.dispose();
      },
    );
  }

  testWidgets(
    'a failed connection never asks the learner to act on it (R11)',
    (tester) async {
      await tester.pumpWidget(
        _host(
          LiveClassroomConnectionFeedbackSurface(
            state: _state(
              audience: LiveClassroomConnectionFeedbackAudience.learner,
              phase: LiveClassroomReconnectPhase.failed,
            ),
            audience: LiveClassroomConnectionFeedbackAudience.learner,
          ),
        ),
      );

      expect(find.text('Kontakten med klassrummet bröts'), findsOneWidget);
      expect(
        find.text(
          'Kontrollerar lektionens status. Du tas in igen om den fortfarande pågår.',
        ),
        findsOneWidget,
      );
      expect(find.textContaining('Ladda om'), findsNothing);
      expect(find.textContaining('Gå in i klassrummet'), findsNothing);
      expect(find.textContaining('live_classroom_reconnect'), findsNothing);
      expect(find.byType(ElevatedButton), findsNothing);
      expect(find.byType(FilledButton), findsNothing);
    },
  );

  testWidgets('a displaced surface states where the lesson is and asks nothing', (
    tester,
  ) async {
    await tester.pumpWidget(
      _host(
        LiveClassroomConnectionFeedbackSurface(
          state: _state(
            audience: LiveClassroomConnectionFeedbackAudience.learner,
            phase: LiveClassroomReconnectPhase.displaced,
          ),
          audience: LiveClassroomConnectionFeedbackAudience.learner,
        ),
      ),
    );

    expect(find.text('Lektionen visas i ett annat fönster'), findsOneWidget);
    expect(find.textContaining('en annan flik eller på en annan enhet'), findsOneWidget);
    expect(find.byType(ElevatedButton), findsNothing);
    expect(find.byType(FilledButton), findsNothing);
  });

  testWidgets(
    'failed recovery never tells the teacher to press a Join that does not '
    'exist (JS-01 teacher auto-join)',
    (tester) async {
      await tester.pumpWidget(
        _host(
          LiveClassroomConnectionFeedbackSurface(
            state: _state(
              audience: LiveClassroomConnectionFeedbackAudience.teacher,
              phase: LiveClassroomReconnectPhase.failed,
            ),
            audience: LiveClassroomConnectionFeedbackAudience.teacher,
          ),
        ),
      );

      expect(find.text('Du behöver gå in igen'), findsOneWidget);
      expect(
        find.text(
          'Ladda om sidan så tas du in i klassrummet igen om lektionen pågår.',
        ),
        findsOneWidget,
      );
      expect(
        find.textContaining('välj sedan Gå in i klassrummet'),
        findsNothing,
      );
    },
  );


  testWidgets('the failed teacher band offers the reload it asks for', (
    tester,
  ) async {
    var reloads = 0;
    await tester.pumpWidget(
      _host(
        LiveClassroomConnectionFeedbackSurface(
          state: _state(
            audience: LiveClassroomConnectionFeedbackAudience.teacher,
            phase: LiveClassroomReconnectPhase.failed,
          ),
          audience: LiveClassroomConnectionFeedbackAudience.teacher,
          onReload: () => reloads += 1,
        ),
      ),
    );

    final press = find.byKey(liveClassroomTeacherConnectionReloadKey);
    expect(press, findsOneWidget);
    expect(
      find.descendant(of: press, matching: find.text('Ladda om sidan')),
      findsOneWidget,
    );
    expect(
      find.text(
        'Ladda om sidan så tas du in i klassrummet igen om lektionen pågår.',
      ),
      findsOneWidget,
    );
    expect(tester.getSize(press).height, greaterThanOrEqualTo(48));
    expect(
      tester.getSemantics(press),
      matchesSemantics(
        label: 'Ladda om sidan',
        isButton: true,
        hasEnabledState: true,
        isEnabled: true,
        isFocusable: true,
        hasTapAction: true,
        hasFocusAction: true,
      ),
    );

    await tester.tap(press);
    await tester.pump();
    expect(reloads, 1);

    await tester.tap(press, warnIfMissed: false);
    await tester.pump();
    expect(reloads, 1);
  });

  testWidgets('without a document to reload the band is the sentence alone', (
    tester,
  ) async {
    await tester.pumpWidget(
      _host(
        LiveClassroomConnectionFeedbackSurface(
          state: _state(
            audience: LiveClassroomConnectionFeedbackAudience.teacher,
            phase: LiveClassroomReconnectPhase.failed,
          ),
          audience: LiveClassroomConnectionFeedbackAudience.teacher,
        ),
      ),
    );

    expect(find.text('Du behöver gå in igen'), findsOneWidget);
    expect(find.byKey(liveClassroomTeacherConnectionReloadKey), findsNothing);
    expect(find.byType(OutlinedButton), findsNothing);
  });

  testWidgets('no other band, and never the learner, is given a press (R11)', (
    tester,
  ) async {
    var reloads = 0;
    for (final audience in LiveClassroomConnectionFeedbackAudience.values) {
      for (final phase in const [
        LiveClassroomReconnectPhase.reconnecting,
        LiveClassroomReconnectPhase.restoring,
        LiveClassroomReconnectPhase.restored,
        LiveClassroomReconnectPhase.failed,
        LiveClassroomReconnectPhase.displaced,
      ]) {
        final teacherFailed =
            audience == LiveClassroomConnectionFeedbackAudience.teacher &&
            phase == LiveClassroomReconnectPhase.failed;
        if (teacherFailed) continue;
        await tester.pumpWidget(
          _host(
            LiveClassroomConnectionFeedbackSurface(
              key: ValueKey<String>('${audience.name}-${phase.name}'),
              state: _state(audience: audience, phase: phase),
              audience: audience,
              onReload: () => reloads += 1,
            ),
          ),
        );

        expect(
          find.byKey(liveClassroomTeacherConnectionReloadKey),
          findsNothing,
          reason: '${audience.name} ${phase.name}',
        );
        expect(find.text('Ladda om sidan'), findsNothing);
      }
    }
    expect(reloads, 0);
  });

  testWidgets('the mounted teacher band reloads through the page provider', (
    tester,
  ) async {
    var reloads = 0;
    final teacherController = _controller(
      role: LiveClassroomReconnectRole.teacher,
    );
    final learnerController = _controller(
      role: LiveClassroomReconnectRole.learner,
    );
    for (final controller in [teacherController, learnerController]) {
      await controller.observeTransportState(
        previous: _transportState(LiveClassroomTransportPhase.reconnecting),
        next: _transportState(LiveClassroomTransportPhase.failed),
      );
    }

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          liveClassroomRuntimeActivationProvider.overrideWithValue(true),
          liveClassroomTeacherReloadProvider.overrideWithValue(
            () => reloads += 1,
          ),
          liveClassroomTeacherReconnectSessionControllerProvider(
            'classroom-1',
          ).overrideWith((ref) => teacherController),
          liveClassroomLearnerReconnectSessionControllerProvider(
            'classroom-1',
          ).overrideWith((ref) => learnerController),
        ],
        child: const MaterialApp(
          home: Scaffold(
            body: Column(
              children: [
                LiveClassroomConnectionFeedback(
                  classroomId: 'classroom-1',
                  audience: LiveClassroomConnectionFeedbackAudience.teacher,
                ),
                LiveClassroomConnectionFeedback(
                  classroomId: 'classroom-1',
                  audience: LiveClassroomConnectionFeedbackAudience.learner,
                ),
              ],
            ),
          ),
        ),
      ),
    );

    expect(find.text('Du behöver gå in igen'), findsOneWidget);
    expect(find.text('Kontakten med klassrummet bröts'), findsOneWidget);
    final press = find.byKey(liveClassroomTeacherConnectionReloadKey);
    expect(press, findsOneWidget);

    await tester.tap(press);
    await tester.pump();
    expect(reloads, 1);
  });

  test('off the web there is no document to reload', () {
    final container = ProviderContainer();
    addTearDown(container.dispose);

    expect(container.read(liveClassroomTeacherReloadProvider), isNull);
  });
}

LiveClassroomConnectionFeedbackPresentation? _presentation({
  required LiveClassroomConnectionFeedbackAudience audience,
  required LiveClassroomReconnectPhase phase,
}) {
  return LiveClassroomConnectionFeedbackPresentation.from(
    state: _state(audience: audience, phase: phase),
    audience: audience,
    showRecovered: true,
  );
}

LiveClassroomReconnectSessionState _state({
  required LiveClassroomConnectionFeedbackAudience audience,
  required LiveClassroomReconnectPhase phase,
}) {
  return LiveClassroomReconnectSessionState(
    role: switch (audience) {
      LiveClassroomConnectionFeedbackAudience.teacher =>
        LiveClassroomReconnectRole.teacher,
      LiveClassroomConnectionFeedbackAudience.learner =>
        LiveClassroomReconnectRole.learner,
    },
    phase: phase,
    reconnectAttempt: phase == LiveClassroomReconnectPhase.reconnecting ? 1 : 2,
    failureReasonCode: phase == LiveClassroomReconnectPhase.failed
        ? 'live_classroom_reconnect.restore_failed'
        : null,
  );
}

Widget _host(Widget child) {
  return MaterialApp(
    home: Scaffold(
      body: Center(child: SizedBox(width: 480, child: child)),
    ),
  );
}

LiveClassroomReconnectSessionController _controller({
  required LiveClassroomReconnectRole role,
}) {
  return LiveClassroomReconnectSessionController(
    role: role,
    restoreSession: () async {},
    failureRecovery: (_) async {},
    observer: _NoopReconnectObserver(),
  );
}

LiveClassroomTransportState _transportState(LiveClassroomTransportPhase phase) {
  return LiveClassroomTransportState(
    classroomId: 'classroom-1',
    phase: phase,
    reconnectAttempt: 0,
  );
}

class _Video extends Fake implements livekit.RemoteVideoTrack {}

class _Audio extends Fake implements livekit.RemoteAudioTrack {}

LiveClassroomRemoteTrackSnapshot<Track> _remote<Track extends Object>(
  Track track,
) => LiveClassroomRemoteTrackSnapshot<Track>(
  participantId: 'teacher',
  publicationId: 'publication',
  trackId: 'track',
  track: track,
  muted: false,
);

class _Room extends Fake
    implements
        LiveClassroomTransportAuthoritySource,
        LiveClassroomTransportRoomBoundary,
        LiveClassroomLearnerSubscribeRoomBoundary<
          livekit.RemoteVideoTrack,
          livekit.RemoteAudioTrack
        > {
  @override
  Future<void> endLearnerSubscription() async {}
}

class _Subscribe
    extends
        LiveClassroomLearnerSubscribeController<
          livekit.RemoteVideoTrack,
          livekit.RemoteAudioTrack
        > {
  _Subscribe()
    : super(
        transportController: LiveClassroomTransportController(
          classroomId: 'classroom-1',
          authoritySource: _Room(),
          roomBoundary: _Room(),
          enabled: false,
        ),
        subscribeBoundary: _Room(),
        enabled: true,
      );

  void put(
    LiveClassroomLearnerSubscribeState<
      livekit.RemoteVideoTrack,
      livekit.RemoteAudioTrack
    >
    next,
  ) => state = next;
}

final class _NoopReconnectObserver
    implements LiveClassroomReconnectSessionObserver {
  @override
  void record({
    required LiveClassroomReconnectRole role,
    required LiveClassroomReconnectPhase phase,
    required int reconnectAttempt,
    String? reasonCode,
    Object? error,
  }) {}
}
