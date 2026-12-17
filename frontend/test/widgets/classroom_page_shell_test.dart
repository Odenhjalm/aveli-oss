import 'dart:async';
import 'dart:convert';
import 'dart:ui' show SemanticsAction, Tristate;
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:dio/dio.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/route_session.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/paywall/application/membership_upgrade_offers.dart';
import 'package:aveli/features/classrooms/application/classroom_entry_view_provider.dart';
import 'package:aveli/features/classrooms/application/classroom_state_delivery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_join_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_runtime_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/application/live_conversation_socket_controller.dart';
import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';
import 'package:aveli/features/classrooms/data/classroom_lesson_end_state.dart';
import 'package:aveli/features/classrooms/data/classroom_live_waiting_state.dart';
import 'package:aveli/features/classrooms/data/live_classroom_join_funnel_repository.dart';
import 'package:aveli/features/classrooms/data/live_conversation_delivered_message.dart';
import 'package:aveli/features/community/application/profile_window_providers.dart';
import 'package:aveli/features/community/data/profile_window_api.dart';
import 'package:aveli/features/community/data/profile_window_model.dart';
import 'package:aveli/features/classrooms/data/live_conversation_socket_boundary.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';
import 'package:aveli/features/classrooms/presentation/classroom_page.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_video_surfaces.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/download/authenticated_download_service.dart';
import 'package:aveli/shared/widgets/app_avatar.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import '../features/community/profile_window_test_fixtures.dart';

void main() {
  testWidgets('a tap on the Teacher Board avatar opens the profile window '
      '(T-E07)', (tester) async {
    final api = _FakeProfileWindowApi();
    await _pumpClassroomPage(
      tester,
      _entryView(
        teacherBoard: const ClassroomTeacherBoard(
          state: 'published',
          visibility: 'visible',
          reasonCode: 'teacher_board_published',
          message: 'Ta med frågan in i veckans övning.',
          effectiveVersion: 7,
          publishedAt: '2026-07-02T10:00:00Z',
          teacher: _teacherBoardTeacher,
        ),
      ),
      size: const Size(820, 900),
      extraOverrides: [
        ...windowReadOverrides(),
        profileWindowApiProvider.overrideWithValue(api),
        profileWindowAvailableProvider.overrideWithValue(true),
      ],
    );
    final trigger = find.byKey(
      const ValueKey<String>('profile-window-trigger-teacher-1'),
    );
    await tester.ensureVisible(trigger);
    final data = tester.getSemantics(trigger).getSemanticsData();
    expect(data.label, _teacherBoardTeacher.displayName);
    expect(data.flagsCollection.isButton, isTrue);
    expect(data.flagsCollection.isFocused, isNot(Tristate.none));
    expect(data.hasAction(SemanticsAction.tap), isTrue);
    await tester.tap(trigger);
    await tester.pumpAndSettle();
    expect(api.fetched, <String>['teacher-1']);
    expect(find.byKey(const ValueKey<String>('profile-window')), findsOneWidget);
    expect(find.text('Anna Andersson'), findsOneWidget);
  });

  testWidgets('Classroom shell renders stable room hierarchy on desktop', (
    tester,
  ) async {
    await _pumpClassroomPage(
      tester,
      _entryView(),
      size: const Size(1180, 1320),
    );

    expect(
      find.byKey(const ValueKey<String>('classroom-shell')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-header')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-timely-area')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-wide-columns')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-mobile-sections')),
      findsNothing,
    );

    expect(find.text('Meditation'), findsOneWidget);
    expect(find.text('Kursfamiljens klassrum'), findsNothing);
    expect(find.text('2 kurser tillgängliga'), findsNothing);
    expect(find.text('Ett rum för den här kursfamiljen'), findsNothing);
    expect(find.text('Det som händer nu'), findsOneWidget);
    expect(find.text('Välkommen till rummet.'), findsOneWidget);
    expect(find.text('Live pågår'), findsOneWidget);
    expect(find.text('Course One'), findsOneWidget);
    expect(find.text('Workbook'), findsOneWidget);
    expect(find.text('First Replay'), findsOneWidget);
    expect(find.textContaining('livekit'), findsNothing);
    expect(find.textContaining('storage'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Classroom shell keeps the same projections in mobile stack', (
    tester,
  ) async {
    await _pumpClassroomPage(tester, _entryView(), size: const Size(390, 900));

    expect(
      find.byKey(const ValueKey<String>('classroom-mobile-sections')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-wide-columns')),
      findsNothing,
    );
    expect(find.text('Kurser'), findsOneWidget);
    expect(find.text('Course One'), findsOneWidget);
    expect(find.text('Course Two'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Classroom shell has bounded loading and sanitized error states',
    (tester) async {
      final completer = Completer<ClassroomEntryViewPayload>();
      await _pumpClassroomPageFuture(
        tester,
        (ref, classroomId) => completer.future,
        size: const Size(390, 720),
      );

      expect(find.text('Klassrummet öppnas.'), findsOneWidget);
      expect(find.text('Rummet förbereds'), findsOneWidget);
      expect(find.textContaining('backend'), findsNothing);
      expect(tester.takeException(), isNull);

      await _pumpClassroomPageFuture(
        tester,
        (ref, classroomId) async =>
            throw StateError('backend provider_url livekit storage leak'),
        size: const Size(390, 720),
      );

      expect(find.text('Klassrummet kunde inte laddas.'), findsOneWidget);
      expect(find.text('Tillfälligt avbrott'), findsOneWidget);
      expect(find.textContaining('provider_url'), findsNothing);
      expect(find.textContaining('livekit'), findsNothing);
      expect(find.textContaining('storage leak'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('Classroom harmonization survives tablet and ultra-wide widths', (
    tester,
  ) async {
    final payload = _entryView();

    await _pumpClassroomPage(
      tester,
      payload,
      size: const Size(720, 1200),
      joinLive: true,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-mobile-sections')),
      findsOneWidget,
    );
    expect(find.text('Det som händer nu'), findsNothing);
    expect(
      find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
      findsOneWidget,
    );
    expect(find.text('Lärartavla just nu'), findsOneWidget);
    expect(find.text('Samtal i rummet'), findsOneWidget);
    expect(tester.takeException(), isNull);

    await _pumpClassroomPage(
      tester,
      payload,
      size: const Size(1440, 1200),
      joinLive: true,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-wide-columns')),
      findsOneWidget,
    );
    expect(find.text('Material under lektionen'), findsOneWidget);
    expect(find.text('Repriser'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Classroom polish stays stable across compact widths', (
    tester,
  ) async {
    const sizes = [
      Size(820, 1300),
      Size(768, 1300),
      Size(430, 1300),
      Size(390, 1300),
      Size(360, 1300),
    ];

    for (final size in sizes) {
      await _pumpClassroomPage(
        tester,
        _entryView(),
        size: size,
        joinLive: true,
      );

      expect(
        find.byKey(const ValueKey<String>('classroom-shared-teacher-video')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-teacher-board')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-conversation')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-course-material')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-shared-participants')),
        findsNothing,
      );
      expect(find.text('Närvaro'), findsNothing);
      expect(tester.takeException(), isNull);
    }
  });

  testWidgets('Classroom large text keeps long projection content readable', (
    tester,
  ) async {
    await _pumpClassroomPage(
      tester,
      _entryView(
        authorizedCourses: const [
          ClassroomAuthorizedCourse(
            courseId: 'course-long',
            slug: 'course-long',
            title:
                'A very long learning path title that should wrap calmly inside the Classroom',
            groupPosition: 1,
            progressionLabel: 'Steg 1',
            entry: ClassroomAuthorizedCourseEntry(
              cover: null,
              lessonTitle:
                  'A very long lesson title that should wrap calmly inside the Classroom',
              lessonLabel: 'Steg 3',
              cta: ClassroomAuthorizedCourseEntryCta(
                type: 'open_course_entry',
                label: 'Fortsätt',
                enabled: true,
                reasonCode: null,
                reasonText: null,
                action: ClassroomAuthorizedCourseEntryCtaAction(
                  type: 'open_course_entry',
                  route: '/course/course-long',
                  courseId: 'course-long',
                  courseSlug: 'course-long',
                ),
              ),
            ),
            accessSource: 'course_access',
          ),
        ],
        teacherBoard: const ClassroomTeacherBoard(
          state: 'published',
          visibility: 'visible',
          reasonCode: 'teacher_board_published',
          message:
              'A longer teacher guidance text should keep its reading rhythm even on a narrow screen with larger text.',
          effectiveVersion: 4,
          publishedAt: '2026-07-02T10:00:00Z',
          teacher: _teacherBoardTeacher,
        ),
        courseMaterial: _courseMaterial(
          title:
              'A very long workbook title that should remain calm and readable',
          description:
              'A longer material description should wrap without clipping.',
        ),
      ),
      size: const Size(390, 1200),
      textScaler: const TextScaler.linear(2),
    );

    expect(
      find.textContaining('very long learning path title'),
      findsOneWidget,
    );
    expect(find.textContaining('very long lesson title'), findsNothing);
    expect(find.textContaining('longer teacher guidance'), findsOneWidget);
    expect(find.textContaining('very long workbook'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Timely area follows backend visibility authority', (
    tester,
  ) async {
    const activeEvents = {
      'opening': 'Live öppnar snart',
      'live': 'Live pågår',
      'ending': 'Live avslutas',
    };

    for (final entry in activeEvents.entries) {
      await _pumpClassroomPage(
        tester,
        _entryView(
          liveState: entry.key,
          nextGathering: _gathering(state: 'unavailable'),
          timelyArea: _timelyArea(state: entry.key, title: entry.value),
        ),
        size: const Size(820, 900),
      );

      expect(
        find.byKey(const ValueKey<String>('classroom-timely-primary')),
        findsOneWidget,
      );
      expect(find.text(entry.value), findsOneWidget);
      expect(find.textContaining('LiveKit'), findsNothing);
      expect(find.textContaining('provider'), findsNothing);
      expect(find.textContaining('room id'), findsNothing);
      expect(tester.takeException(), isNull);
    }

    for (final state in const ['ended', 'unavailable']) {
      await _pumpClassroomPage(
        tester,
        _entryView(liveState: state, timelyArea: _hiddenTimelyArea()),
        size: const Size(820, 900),
      );

      expect(
        find.byKey(const ValueKey<String>('classroom-timely-area')),
        findsNothing,
      );
      expect(find.text('Det som händer nu'), findsNothing);
      expect(find.text('Live är avslutad'), findsNothing);
      expect(find.text('Ingen liveaktivitet just nu'), findsNothing);
      expect(tester.takeException(), isNull);
    }
  });

  testWidgets(
    'Timely area renders backend Live event over scheduled gathering',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(
          liveState: 'live',
          nextGathering: _gathering(
            state: 'scheduled',
            startsAt: '2026-07-02T10:00:00Z',
            endsAt: '2026-07-02T11:00:00Z',
          ),
        ),
        size: const Size(820, 900),
      );

      expect(find.text('Live pågår'), findsOneWidget);
      expect(find.text('Nästa samling'), findsNothing);
      expect(find.textContaining('2026-07-02T10:00:00Z'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('Learner Live Classroom transition follows backend Live states', (
    tester,
  ) async {
    await _pumpClassroomPage(
      tester,
      _entryView(
        liveState: 'opening',
        nextGathering: _gathering(state: 'scheduled'),
      ),
      size: const Size(820, 1000),
    );

    expect(
      find.byKey(const ValueKey<String>('classroom-live-transition')),
      findsOneWidget,
    );
    expect(find.text('Väntar'), findsNothing);
    expect(find.text('Klassrummet börjar'), findsNothing);
    expect(find.text('Lektionen pågår'), findsNothing);
    expect(
      find.descendant(
        of: find.byKey(const ValueKey<String>('classroom-live-transition')),
        matching: find.byType(Wrap),
      ),
      findsNothing,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-live-teacher-appears')),
      findsNothing,
    );
    expect(find.text('Läraren är här'), findsNothing);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('transport', findRichText: true), findsNothing);
    expect(find.textContaining('LiveKit'), findsNothing);

    await _pumpClassroomPage(
      tester,
      _entryView(
        liveState: 'live',
        nextGathering: _gathering(state: 'scheduled'),
      ),
      size: const Size(390, 1000),
    );

    expect(
      find.byKey(const ValueKey<String>('classroom-live-transition')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-live-teacher-appears')),
      findsNothing,
    );
    expect(find.text('Lektionen har börjat'), findsOneWidget);
    expect(
      find.text(
        'Du tas in i klassrummet när det är klart. Du behöver inte göra något.',
      ),
      findsOneWidget,
    );
    expect(
      find.textContaining('Lärarens bild visas här', findRichText: true),
      findsNothing,
    );
    expect(find.text('Läraren är här'), findsNothing);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('transport', findRichText: true), findsNothing);
    expect(find.textContaining('LiveKit'), findsNothing);
    expect(tester.takeException(), isNull);
  });


  testWidgets(
    'outside the room: the waiting card and the heading both stand',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(liveState: 'live'),
        size: const Size(390, 1100),
        joinLive: false,
      );

      expect(
        find.byKey(const ValueKey<String>('classroom-live-transition')),
        findsOneWidget,
      );
      expect(find.text('Lektionen har börjat'), findsOneWidget);
      expect(
        find.text(
          'Du tas in i klassrummet när det är klart. Du behöver inte göra något.',
        ),
        findsOneWidget,
      );
      expect(find.text('Väntar'), findsNothing);
      expect(find.text('Klassrummet börjar'), findsNothing);
      expect(find.text('Lektionen pågår'), findsNothing);
      expect(find.text('Det som händer nu'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'admitted: the waiting card and the heading both give way to the room',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(liveState: 'live'),
        size: const Size(390, 1100),
        joinLive: true,
      );

      expect(
        find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-live-transition')),
        findsNothing,
      );
      expect(find.text('Lektionen har börjat'), findsNothing);
      expect(
        find.text(
          'Du tas in i klassrummet när det är klart. Du behöver inte göra något.',
        ),
        findsNothing,
      );
      expect(find.text('Klassrummet börjar'), findsNothing);
      expect(find.text('Det som händer nu'), findsNothing);
      expect(find.text('Live pågår'), findsNothing);
      expect(find.text('Du är i klassrummet'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'falling out of the room brings the waiting card and heading back',
    (tester) async {
      final payload = _entryView(liveState: 'live');
      await _pumpClassroomPage(
        tester,
        payload,
        size: const Size(390, 1100),
        joinLive: true,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
        findsOneWidget,
      );
      expect(find.text('Det som händer nu'), findsNothing);

      await _pumpClassroomPage(
        tester,
        _entryView(liveState: 'ending'),
        size: const Size(390, 1100),
        joinLive: false,
      );

      expect(
        find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-live-transition')),
        findsOneWidget,
      );
      expect(find.text('Det som händer nu'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'a learner with no join opportunity keeps the heading at every live state',
    (tester) async {
      for (final state in const ['opening', 'live', 'ending']) {
        await _pumpClassroomPage(
          tester,
          _entryView(liveState: state),
          size: const Size(390, 1100),
          joinLive: false,
        );

        expect(
          find.text('Det som händer nu'),
          findsOneWidget,
          reason: 'heading missing at $state',
        );
        expect(
          find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
          findsNothing,
          reason: 'workspace mounted without admission at $state',
        );
        expect(tester.takeException(), isNull);
      }
    },
  );


  testWidgets(
    'L2.S5: live surface without a catalog statement renders no waiting card '
    'and invents no copy',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(
          liveState: 'live',
          liveWaitingState: ClassroomLiveWaitingState.inactive,
        ),
        size: const Size(390, 1000),
        joinLive: false,
      );

      expect(find.text('Lektionen har börjat'), findsNothing);
      expect(find.text('Lektionen pågår'), findsNothing);
      expect(
        find.textContaining('Lärarens bild visas här', findRichText: true),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-live-join-presence')),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'L2.S5: no learner waiting state carries a troubleshooting, reload, or '
    'reconnect prompt (R11)',
    (tester) async {
      for (final state in ['scheduled', 'preparing', 'opening', 'live']) {
        await _pumpClassroomPage(
          tester,
          _entryView(liveState: state),
          size: const Size(390, 1000),
          joinLive: false,
        );
        for (final forbidden in [
          'Ladda om',
          'ladda om',
          'Försök igen',
          'försök igen',
          'Kontrollera din anslutning',
          'anslutningen',
          'felsök',
        ]) {
          expect(
            find.textContaining(forbidden, findRichText: true),
            findsNothing,
            reason: 'state=$state must not ask the learner to act ($forbidden)',
          );
        }
      }
      expect(tester.takeException(), isNull);
    },
  );


  testWidgets(
    'countdown ticks from the backend target and never from a client-derived '
    'time',
    (tester) async {
      final target = DateTime.now().toUtc().add(
        const Duration(minutes: 1, seconds: 30),
      );
      await _pumpClassroomPage(
        tester,
        _entryView(
          liveState: 'scheduled',
          gatheringCountdown: _gatheringCountdown(
            mode: 'until_starts',
            targetAt: target.toIso8601String(),
          ),
        ),
        size: const Size(390, 1100),
        joinLive: false,
      );

      final countdown = find.byKey(
        const ValueKey<String>('classroom-gathering-countdown'),
      );
      expect(countdown, findsOneWidget);
      expect(find.textContaining('Börjar om 01:2'), findsOneWidget);

      await tester.pump(const Duration(seconds: 5));
      expect(find.textContaining('Börjar om 01:2'), findsOneWidget);
      await tester.pump(const Duration(seconds: 60));
      expect(find.textContaining('Börjar om 00:2'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'countdown zero state yields the backend due sentence and never flips the '
    'surface to live',
    (tester) async {
      final target = DateTime.now().toUtc().add(const Duration(seconds: 2));
      await _pumpClassroomPage(
        tester,
        _entryView(
          liveState: 'scheduled',
          gatheringCountdown: _gatheringCountdown(
            mode: 'until_starts',
            targetAt: target.toIso8601String(),
          ),
        ),
        size: const Size(390, 1100),
        joinLive: false,
      );

      expect(find.textContaining('Börjar om'), findsOneWidget);
      await tester.pump(const Duration(seconds: 4));

      expect(find.text('Samlingen kan börja när som helst.'), findsOneWidget);
      expect(find.textContaining('Börjar om'), findsNothing);
      expect(find.textContaining('00:00'), findsNothing);
      expect(find.textContaining('Ladda om', findRichText: true), findsNothing);
      expect(
        find.textContaining('Försök igen', findRichText: true),
        findsNothing,
      );
      expect(find.text('Lektionen har inte börjat än'), findsOneWidget);
      expect(find.text('Lektionen har börjat'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'countdown without backend words renders nothing rather than a bare '
    'number',
    (tester) async {
      final target = DateTime.now().toUtc().add(const Duration(minutes: 5));
      await _pumpClassroomPage(
        tester,
        _entryView(
          liveState: 'scheduled',
          gatheringCountdown: ClassroomGatheringCountdown.fromJson(
            <String, dynamic>{
              'mode': 'until_starts',
              'target_at': target.toIso8601String(),
              'text_bundles': <Object?>[],
            },
          ),
        ),
        size: const Size(390, 1100),
        joinLive: false,
      );

      expect(
        find.byKey(const ValueKey<String>('classroom-gathering-countdown')),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'Learner Join owns one blue indicator and opens only after connection',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(liveState: 'live'),
        size: const Size(390, 1100),
        textScaler: const TextScaler.linear(2),
        joinLive: false,
      );

      expect(
        find.byKey(
          const ValueKey<String>(
            'classroom-join-presence-join_presence:gathering-1',
          ),
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
        findsNothing,
      );
      expect(find.text('Gå in i klassrummet'), findsNothing);
      expect(find.text('Försök igen'), findsNothing);
      expect(
        find.text(
          'Lektionen är öppen. Välj Gå in i klassrummet för att gå in eller komma tillbaka.',
        ),
        findsNothing,
      );

      await _pumpClassroomPage(
        tester,
        _entryView(liveState: 'live'),
        size: const Size(390, 1100),
        textScaler: const TextScaler.linear(2),
        joinLive: true,
      );
      final workspace = find.byKey(
        const ValueKey<String>('classroom-shared-live-workspace'),
      );
      expect(workspace, findsOneWidget);
      final joinedAnnouncement = tester
          .widgetList<Semantics>(find.byType(Semantics))
          .where(
            (widget) =>
                widget.properties.liveRegion == true &&
                widget.properties.label == 'Du är i liveklassrummet.',
          );
      expect(joinedAnnouncement, hasLength(1));
      expect(
        find.descendant(
          of: workspace,
          matching: find.text('Du är i klassrummet'),
        ),
        findsOneWidget,
      );
      expect(find.textContaining('token', findRichText: true), findsNothing);
      expect(find.textContaining('provider', findRichText: true), findsNothing);
      expect(
        find.textContaining('transport', findRichText: true),
        findsNothing,
      );
      expect(find.textContaining('LiveKit'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'overtime-stale live session never presents an open signal to learners',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(
          liveState: 'ending',
          liveReasonCode: 'live_overtime_closure_pending',
        ),
        size: const Size(390, 1100),
        joinLive: false,
      );

      expect(find.text('Lektionen har dragit över'), findsOneWidget);
      expect(
        find.text(
          'Du kan inte längre gå in i den här livelektionen. Klassrummets samtal och kursmaterial finns kvar.',
        ),
        findsOneWidget,
      );
      expect(
        find.text(
          'Lektionen är öppen. Välj Gå in i klassrummet för att gå in eller komma tillbaka.',
        ),
        findsNothing,
      );
      expect(find.text('Gå in i klassrummet'), findsNothing);
      expect(
        find.byKey(const ValueKey<String>('classroom-live-join-presence')),
        findsNothing,
      );
      expect(
        find.text(
          'Vänta kvar – när läraren är klar finns klassrummet kvar för dig.',
        ),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'ordinary ending state keeps the waiting presentation for learners',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(liveState: 'ending'),
        size: const Size(390, 1100),
        joinLive: false,
      );

      expect(find.text('Lektionen avslutas'), findsWidgets);
      expect(
        find.text(
          'Vänta kvar – när läraren är klar finns klassrummet kvar för dig.',
        ),
        findsOneWidget,
      );
      expect(find.text('Lektionen har dragit över'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'Learner refresh returns to the same explicit Join without duplicating identity',
    (tester) async {
      final payload = _entryView(liveState: 'live');
      await _pumpClassroomPage(
        tester,
        payload,
        size: const Size(390, 1100),
        joinLive: true,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
        findsOneWidget,
      );

      await _pumpClassroomPage(tester, payload, size: const Size(390, 1100));

      expect(
        find.byKey(
          const ValueKey<String>(
            'classroom-join-presence-join_presence:gathering-1',
          ),
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-live-join-presence')),
        findsOneWidget,
      );
      expect(find.text('Gå in i klassrummet'), findsNothing);
      expect(
        find.text(
          'Lektionen är öppen. Välj Gå in i klassrummet för att gå in eller komma tillbaka.',
        ),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
        findsNothing,
      );
      expect(find.textContaining('token', findRichText: true), findsNothing);
      expect(
        find.textContaining('transport', findRichText: true),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'Learner shared live Classroom centers teacher and reuses projections',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(
          liveState: 'live',
          waitingRoom: _waitingRoom(
            expectedCount: 8,
            joinedCount: 6,
            readyCount: 5,
            waitingCount: 1,
            pendingCount: 2,
          ),
        ),
        size: const Size(1180, 1500),
        joinLive: true,
      );

      expect(
        find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-shared-teacher-video')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-shared-learner-video')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-shared-participants')),
        findsNothing,
      );
      expect(find.text('Närvaro'), findsNothing);
      expect(
        find.descendant(
          of: find.byKey(
            const ValueKey<String>('classroom-shared-teacher-video'),
          ),
          matching: find.text('Väntar på lärarens bild'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(
            const ValueKey<String>('classroom-shared-teacher-video'),
          ),
          matching: find.textContaining('Lektionen pågår. Stanna kvar'),
        ),
        findsOneWidget,
      );
      expect(find.text('Läraren är här'), findsNothing);
      expect(find.text('Din plats i rummet'), findsNothing);
      expect(
        find.byKey(const ValueKey<String>('classroom-teacher-board')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-conversation')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-course-material')),
        findsOneWidget,
      );
      expect(find.textContaining('token', findRichText: true), findsNothing);
      expect(find.textContaining('provider', findRichText: true), findsNothing);
      expect(
        find.textContaining('transport', findRichText: true),
        findsNothing,
      );
      expect(find.textContaining('LiveKit'), findsNothing);
      expect(
        find.textContaining('videomöte', findRichText: true),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'keeps the learner conversation below the video at wide and narrow '
    'widths',
    (tester) async {
      for (final size in const <Size>[
        Size(1180, 1500),
        Size(430, 1300),
      ]) {
        await _pumpClassroomPage(
          tester,
          _entryView(liveState: 'live'),
          size: size,
          joinLive: true,
        );

        expect(
          find.descendant(
            of: find.byKey(
              const ValueKey<String>('classroom-shared-live-primary-column'),
            ),
            matching: find.text('Samtal i rummet'),
          ),
          findsOneWidget,
        );
        expect(
          find.descendant(
            of: find.byKey(
              const ValueKey<String>('classroom-shared-live-side-rail'),
            ),
            matching: find.text('Lärartavla just nu'),
          ),
          findsOneWidget,
        );
        expect(
          find.descendant(
            of: find.byKey(
              const ValueKey<String>('classroom-shared-live-side-rail'),
            ),
            matching: find.text('Material under lektionen'),
          ),
          findsOneWidget,
        );
      }
    },
  );

  testWidgets(
    'Learner Classroom renders shared broadcast without new concepts',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(
          liveState: 'live',
          liveGatheringId: 'shared-gathering-1',
          nextGathering: _gathering(state: 'unavailable'),
        ),
        size: const Size(390, 1100),
        joinLive: true,
      );

      expect(
        find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
        findsOneWidget,
      );
      expect(find.text('Live pågår'), findsNothing);
      expect(find.textContaining('Målgrupp'), findsNothing);
      expect(find.textContaining('Audience'), findsNothing);
      expect(find.textContaining('Cross-Classroom'), findsNothing);
      expect(find.textContaining('Eligible'), findsNothing);
      expect(find.textContaining('provider', findRichText: true), findsNothing);
      expect(
        find.textContaining('transport', findRichText: true),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('Learner live recording indication remains Classroom-safe', (
    tester,
  ) async {
    await _pumpClassroomPage(
      tester,
      _entryView(
        liveState: 'live',
        recording: const ClassroomRecording(
          state: 'recording',
          visibility: 'visible',
          reasonCode: 'classroom.recording.active',
        ),
      ),
      size: const Size(390, 1300),
      joinLive: true,
    );

    final indicator = find.byKey(
      const ValueKey<String>('classroom-live-recording-indicator'),
    );
    await tester.ensureVisible(indicator);
    await tester.pumpAndSettle();

    expect(indicator, findsOneWidget);
    expect(
      find.descendant(
        of: indicator,
        matching: find.text('Lektionen spelas in'),
      ),
      findsOneWidget,
    );
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('storage', findRichText: true), findsNothing);
    expect(find.textContaining('artifact', findRichText: true), findsNothing);
    expect(find.textContaining('replay', findRichText: true), findsNothing);
    expect(find.textContaining('LiveKit'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Learner projection renders canonical Recording meanings only', (
    tester,
  ) async {
    const states = <String, String>{
      'available': 'Ingen inspelning',
      'unavailable': 'Inspelning inte tillgänglig',
      'starting': 'Inspelning startar',
      'recording': 'Lektionen spelas in',
      'stopping': 'Inspelning avslutas',
      'finalizing': 'Inspelning färdigställs',
      'completed': 'Inspelning är klar',
      'failed': 'Inspelning inte tillgänglig',
      'cancelled': 'Ingen inspelning',
      'support_required': 'Inspelning inte tillgänglig',
    };

    for (final state in states.entries) {
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      await _pumpClassroomPage(
        tester,
        _entryView(
          liveState: 'live',
          recording: ClassroomRecording(
            state: state.key,
            visibility: 'visible',
            reasonCode: 'classroom.recording.${state.key}',
          ),
        ),
        size: const Size(390, 1300),
        joinLive: true,
      );

      final indicator = find.byKey(
        const ValueKey<String>('classroom-live-recording-indicator'),
      );
      await tester.ensureVisible(indicator);
      await tester.pumpAndSettle();
      expect(
        find.descendant(of: indicator, matching: find.text(state.value)),
        findsOneWidget,
        reason: state.key,
      );
      expect(
        find.descendant(
          of: indicator,
          matching: find.textContaining('provider', findRichText: true),
        ),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    }
  });

  testWidgets('Learner sees Classroom closing and returned states', (
    tester,
  ) async {
    AveliObservability.resetForTesting();
    await _pumpClassroomPage(
      tester,
      _entryView(
        liveState: 'ending',
        replay: _replay(state: 'unavailable', items: const []),
      ),
      size: const Size(390, 1200),
    );

    expect(
      find.byKey(const ValueKey<String>('classroom-live-closing')),
      findsOneWidget,
    );
    expect(find.text('Lektionen avslutas'), findsWidgets);
    expect(find.text('Klassrummet återgår'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
      findsNothing,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-live-join-readiness')),
      findsNothing,
    );
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('transport', findRichText: true), findsNothing);
    expect(find.textContaining('LiveKit'), findsNothing);

    await _pumpClassroomPage(
      tester,
      _entryView(
        liveState: 'ended',
        replay: _replay(state: 'unavailable', items: const []),
      ),
      size: const Size(390, 1200),
    );

    expect(
      find.byKey(const ValueKey<String>('classroom-live-closing')),
      findsOneWidget,
    );
    expect(find.text('Lektionen är slut'), findsOneWidget);
    expect(
      find.text(
        'Samtalet hörde till lektionen och tas bort snart. '
        'Klassrummets samtal och kursmaterial finns kvar. '
        'Du behöver inte göra något.',
      ),
      findsOneWidget,
    );
    expect(find.text('Klassrummet finns kvar'), findsOneWidget);
    expect(find.text('Grupp Chatt'), findsOneWidget);
    expect(find.text('Kursmaterial'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
      findsNothing,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-live-join-readiness')),
      findsNothing,
    );

    final eventNames = AveliObservability.eventsSnapshot()
        .map((event) => event['event_name'])
        .toList();
    expect(eventNames, contains('learner_lesson_ending_rendered'));
    expect(eventNames, contains('learner_returned_to_classroom'));
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'a closed lesson whose statement did not arrive renders no end-state card',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(
          liveState: 'ended',
          lessonEndState: ClassroomLessonEndState.inactive,
          replay: _replay(state: 'unavailable', items: const []),
        ),
        size: const Size(390, 1200),
      );

      expect(
        find.byKey(const ValueKey<String>('classroom-live-closing')),
        findsNothing,
      );
      expect(find.text('Lektionen är slut'), findsNothing);
      expect(find.textContaining('finns kvar'), findsNothing);

      expect(find.text('Grupp Chatt'), findsOneWidget);
      expect(find.text('Kursmaterial'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('Timely area renders only backend-visible Next Gathering event', (
    tester,
  ) async {
    await _pumpClassroomPage(
      tester,
      _entryView(
        liveState: 'unavailable',
        nextGathering: _gathering(
          state: 'scheduled',
          startsAt: '2026-07-02T10:00:00Z',
          endsAt: '2026-07-02T11:00:00Z',
        ),
        timelyArea: _timelyArea(
          eventKind: 'next_gathering',
          state: 'scheduled',
          title: 'Nästa samling',
          subtitle: '2 juli 2026 kl. 12:00-13:00',
        ),
      ),
      size: const Size(390, 900),
    );

    expect(find.text('Nästa samling'), findsOneWidget);
    expect(find.textContaining('12:00-13:00'), findsOneWidget);
    expect(find.textContaining('2026-07-02T10:00:00Z'), findsNothing);

    await _pumpClassroomPage(
      tester,
      _entryView(
        liveState: 'unavailable',
        nextGathering: _gathering(
          state: 'cancelled',
          startsAt: '2026-07-02T10:00:00Z',
        ),
        timelyArea: _hiddenTimelyArea(),
      ),
      size: const Size(390, 900),
    );

    expect(find.text('Samlingen är inställd'), findsNothing);
    expect(find.text('Det som händer nu'), findsNothing);
    expect(find.textContaining('2026-07-02T10:00:00Z'), findsNothing);

    await _pumpClassroomPage(
      tester,
      _entryView(
        liveState: 'unavailable',
        nextGathering: _gathering(state: 'unavailable'),
        timelyArea: _hiddenTimelyArea(),
      ),
      size: const Size(390, 900),
    );

    expect(find.text('Ingen liveaktivitet just nu'), findsNothing);
    expect(find.text('Det som händer nu'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Learner Classroom renders projected Gathering without new audience concepts',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(
          liveState: 'unavailable',
          nextGathering: _gathering(
            state: 'scheduled',
            startsAt: '2026-08-04T10:00:00Z',
            endsAt: '2026-08-04T11:00:00Z',
            title: 'Morgoncirkel',
          ),
          timelyArea: _timelyArea(
            eventKind: 'next_gathering',
            state: 'scheduled',
            title: 'Morgoncirkel',
            subtitle: '4 augusti 2026 kl. 12:00-13:00',
          ),
        ),
        size: const Size(390, 900),
      );

      expect(find.text('Morgoncirkel'), findsOneWidget);
      expect(find.textContaining('12:00-13:00'), findsOneWidget);
      expect(find.textContaining('Målgrupp'), findsNothing);
      expect(find.textContaining('Audience'), findsNothing);
      expect(find.textContaining('Cross-Classroom'), findsNothing);
      expect(find.textContaining('Eligible'), findsNothing);
      expect(find.textContaining('provider', findRichText: true), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'Timely area keeps the same primary state on mobile and desktop',
    (tester) async {
      final payload = _entryView(
        liveState: 'unavailable',
        nextGathering: _gathering(
          state: 'scheduled',
          startsAt: '2026-07-02T10:00:00Z',
        ),
        timelyArea: _timelyArea(
          eventKind: 'next_gathering',
          state: 'scheduled',
          title: 'Nästa samling',
        ),
      );

      await _pumpClassroomPage(tester, payload, size: const Size(390, 900));
      expect(find.text('Nästa samling'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('classroom-timely-primary')),
        findsOneWidget,
      );

      await _pumpClassroomPage(tester, payload, size: const Size(1180, 900));
      expect(find.text('Nästa samling'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('classroom-timely-primary')),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('Teacher Board renders current guidance without internals', (
    tester,
  ) async {
    await _pumpClassroomPage(
      tester,
      _entryView(
        teacherBoard: const ClassroomTeacherBoard(
          state: 'published',
          visibility: 'visible',
          reasonCode: 'teacher_board_published',
          message: 'Ta med frågan in i veckans övning.',
          effectiveVersion: 7,
          publishedAt: '2026-07-02T10:00:00Z',
          teacher: _teacherBoardTeacher,
        ),
      ),
      size: const Size(820, 900),
    );

    expect(
      find.byKey(const ValueKey<String>('classroom-teacher-board')),
      findsOneWidget,
    );
    final teacherBoard = find.byKey(
      const ValueKey<String>('classroom-teacher-board'),
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-teacher-board-identity')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-teacher-board-avatar')),
      findsOneWidget,
    );
    final avatar = tester.widget<AppAvatar>(
      find.byKey(const ValueKey<String>('classroom-teacher-board-avatar')),
    );
    expect(avatar.url, 'http://localhost:8080/profiles/avatar/avatar-1');
    expect(find.text('Aveli Teacher'), findsOneWidget);
    expect(find.text('Läraren'), findsNothing);
    expect(find.text('Aktuell vägledning'), findsNothing);
    expect(
      find.descendant(
        of: teacherBoard,
        matching: find.byIcon(Icons.auto_stories_outlined),
      ),
      findsNothing,
    );
    expect(find.text('Ta med frågan in i veckans övning.'), findsOneWidget);
    expect(
      find.descendant(
        of: teacherBoard,
        matching: find.textContaining('Uppdaterad'),
      ),
      findsOneWidget,
    );
    expect(find.textContaining('2026-07-02T10:00:00Z'), findsNothing);
    expect(find.textContaining('teacher_board_published'), findsNothing);
    expect(find.textContaining('effective'), findsNothing);
    expect(find.textContaining('version'), findsNothing);
    expect(find.textContaining('Svara'), findsNothing);
    expect(find.textContaining('Kommentar'), findsNothing);
    expect(find.textContaining('LiveKit'), findsNothing);
    expect(find.textContaining('provider'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Teacher Board identity falls back when avatar is missing', (
    tester,
  ) async {
    await _pumpClassroomPage(
      tester,
      _entryView(
        teacherBoard: const ClassroomTeacherBoard(
          state: 'published',
          visibility: 'visible',
          reasonCode: 'teacher_board_published',
          message: 'Ta med frågan in i veckans övning.',
          effectiveVersion: 7,
          publishedAt: '2026-07-02T10:00:00Z',
          teacher: ClassroomTeacherBoardTeacher(
            id: 'teacher-1',
            displayName: 'Aveli Teacher',
          ),
        ),
      ),
      size: const Size(390, 900),
    );

    expect(
      find.byKey(const ValueKey<String>('classroom-teacher-board-identity')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-teacher-board-avatar')),
      findsOneWidget,
    );
    expect(find.text('Aveli Teacher'), findsOneWidget);
    expect(find.text('Ta med frågan in i veckans övning.'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Teacher Board empty state keeps the room complete', (
    tester,
  ) async {
    await _pumpClassroomPage(
      tester,
      _entryView(
        teacherBoard: const ClassroomTeacherBoard(
          state: 'empty',
          visibility: 'visible',
          reasonCode: 'teacher_board_empty',
          message: null,
          effectiveVersion: null,
          publishedAt: null,
        ),
      ),
      size: const Size(390, 900),
    );

    expect(find.text('Lärartavlan är stilla just nu.'), findsOneWidget);
    expect(
      find.text('När läraren publicerar vägledning visas den här.'),
      findsNothing,
    );
    expect(find.textContaining('error'), findsNothing);
    expect(find.textContaining('teacher_board_empty'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Teacher Board preserves meaning across responsive layouts', (
    tester,
  ) async {
    final payload = _entryView(
      teacherBoard: const ClassroomTeacherBoard(
        state: 'published',
        visibility: 'visible',
        reasonCode: 'teacher_board_published',
        message: 'Rummet börjar med en stilla orientering.',
        effectiveVersion: 3,
        publishedAt: '2026-07-02T10:00:00Z',
        teacher: _teacherBoardTeacher,
      ),
    );

    await _pumpClassroomPage(tester, payload, size: const Size(390, 900));
    expect(
      find.text('Rummet börjar med en stilla orientering.'),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-teacher-board')),
      findsOneWidget,
    );

    await _pumpClassroomPage(tester, payload, size: const Size(1180, 900));
    expect(
      find.text('Rummet börjar med en stilla orientering.'),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('classroom-teacher-board')),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('Authorized Courses render backend course cards', (tester) async {
    await _pumpClassroomPage(tester, _entryView(), size: const Size(820, 1100));

    expect(
      find.byKey(const ValueKey<String>('classroom-authorized-courses')),
      findsOneWidget,
    );
    expect(find.text('Kurser'), findsOneWidget);
    expect(find.text('Lektioner'), findsNothing);
    expect(find.text('Fortsätt in i lärandet'), findsNothing);
    expect(find.text('2 lärvägar är öppna i rummet.'), findsNothing);
    expect(find.text('Lärväg 1'), findsNothing);
    expect(find.text('Lärväg 2'), findsNothing);
    expect(find.text('Tillgänglig'), findsNothing);
    expect(find.text('Course One'), findsOneWidget);
    expect(find.text('Course Two'), findsOneWidget);
    expect(find.text('Lesson One'), findsNothing);
    expect(find.text('Lesson Two'), findsNothing);
    expect(find.text('Introduktion'), findsOneWidget);
    expect(find.text('Steg 1'), findsOneWidget);
    expect(find.text('Fortsätt'), findsNWidgets(2));
    expect(find.byType(GradientButton), findsNWidgets(2));
    expect(
      find.byKey(
        const ValueKey<String>('authorized-course-cover-image-course-one'),
      ),
      findsOneWidget,
    );
    expect(
      find.byKey(
        const ValueKey<String>('authorized-course-cover-fallback-course-two'),
      ),
      findsOneWidget,
    );
    expect(find.byIcon(Icons.auto_stories_rounded), findsNothing);
    expect(
      find.descendant(
        of: find.byKey(
          const ValueKey<String>('authorized-course-open-course-one'),
        ),
        matching: find.byIcon(Icons.arrow_forward_rounded),
      ),
      findsNothing,
    );
    expect(
      find.text('Öppnar kursen som hör till den här kursfamiljen.'),
      findsNothing,
    );
    expect(find.textContaining('course-1'), findsNothing);
    expect(find.textContaining('course_access'), findsNothing);
    expect(find.textContaining('Journey'), findsNothing);
    expect(find.textContaining('Explore'), findsNothing);
    expect(find.textContaining('provider'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a short Course call to action sits at the right of the step line', (
    tester,
  ) async {
    await _pumpClassroomPage(
      tester,
      _entryView(
        authorizedCourses: [
          _authorizedCourse(
            courseId: 'course-1',
            slug: 'course-one',
            title: 'Exempelkurs steg 1 av 3',
            groupPosition: 1,
            progressionLabel: 'Steg 1',
            lessonTitle: 'Lesson One',
            lessonLabel: 'Steg 1',
            coverUrl: null,
            coverAlt: null,
            ctaLabel: 'Öppna',
          ),
        ],
      ),
      size: const Size(1440, 1000),
    );

    final button = find.byKey(
      const ValueKey<String>('authorized-course-open-course-one'),
    );
    await tester.ensureVisible(button);
    await tester.pumpAndSettle();

    final section = tester.getRect(
      find.byKey(const ValueKey<String>('classroom-authorized-courses')),
    );
    final title = tester.getRect(find.text('Exempelkurs steg 1 av 3'));
    final step = tester.getRect(find.text('Steg 1'));
    final action = tester.getRect(button);

    expect(action.top, greaterThanOrEqualTo(title.bottom));
    expect(action.left, greaterThan(step.right));
    expect((action.center.dy - step.center.dy).abs(), lessThan(14));
    expect(action.right, lessThanOrEqualTo(section.right));
    expect(tester.takeException(), isNull);
  });

  testWidgets('a long Course call to action steps down instead of being cut', (
    tester,
  ) async {
    await _pumpClassroomPage(
      tester,
      _entryView(
        authorizedCourses: [
          _authorizedCourse(
            courseId: 'course-1',
            slug: 'course-one',
            title: 'Course One',
            groupPosition: 1,
            progressionLabel: 'Introduktion',
            lessonTitle: 'Lesson One',
            lessonLabel: 'Introduktion',
            coverUrl: null,
            coverAlt: null,
            ctaLabel: 'Välj en till introduktionskurs',
          ),
        ],
      ),
      size: const Size(1440, 1000),
    );

    final button = find.byKey(
      const ValueKey<String>('authorized-course-open-course-one'),
    );
    await tester.ensureVisible(button);
    await tester.pumpAndSettle();

    final section = tester.getRect(
      find.byKey(const ValueKey<String>('classroom-authorized-courses')),
    );
    final action = tester.getRect(button);

    expect(find.text('Välj en till introduktionskurs'), findsOneWidget);
    expect(action.left, greaterThanOrEqualTo(section.left));
    expect(action.right, lessThanOrEqualTo(section.right));
    expect(tester.takeException(), isNull);
  });

  testWidgets('Authorized Courses empty state stays calm and complete', (
    tester,
  ) async {
    await _pumpClassroomPage(
      tester,
      _entryView(authorizedCourses: const []),
      size: const Size(390, 900),
    );

    expect(find.text('Meditation'), findsOneWidget);
    expect(find.text('0 kurser tillgängliga'), findsNothing);
    expect(find.text('Inga kurser är öppna här ännu.'), findsOneWidget);
    expect(
      find.text('När en kurs blir tillgänglig i klassrummet visas den här.'),
      findsNothing,
    );
    expect(find.textContaining('access'), findsNothing);
    expect(find.textContaining('backend'), findsNothing);
    expect(find.textContaining('error'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Authorized Courses route through accepted Course route', (
    tester,
  ) async {
    await _pumpClassroomPageRouter(
      tester,
      _entryView(),
      size: const Size(390, 1000),
    );

    final openCourse = find.byKey(
      const ValueKey<String>('authorized-course-open-course-one'),
    );
    await tester.ensureVisible(openCourse);
    await tester.pumpAndSettle();
    await tester.tap(openCourse);
    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey<String>('course-route-course-one')),
      findsOneWidget,
    );
    expect(find.text('Course route course-one'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'a cold deep link straight onto the Classroom route carries her entry '
    'intent',
    (tester) async {
      final harness = await _pumpClassroomDeepLink(
        tester,
        initialLocation: RoutePath.classroomWithId('classroom-1'),
      );

      expect(harness.join.state.isJoined, isTrue);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'the email link taken through login still carries her entry intent',
    (tester) async {
      final harness = await _pumpClassroomDeepLink(
        tester,
        initialLocation: RoutePath.login,
      );

      expect(find.byKey(const ValueKey<String>('login-route')), findsOneWidget);
      expect(harness.join.state.isJoined, isFalse);

      harness.router.go(RoutePath.classroomWithId('classroom-1'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 1));
      await tester.pumpAndSettle();

      expect(harness.join.state.isJoined, isTrue);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('a trailing slash on the email link still lets her in', (
    tester,
  ) async {
    final harness = await _pumpClassroomDeepLink(
      tester,
      initialLocation: '/classrooms/classroom-1/',
    );

    expect(harness.join.state.isJoined, isTrue);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a route naming another Classroom still closes the gate', (
    tester,
  ) async {
    final harness = await _pumpClassroomDeepLink(
      tester,
      initialLocation: RoutePath.classroomWithId('classroom-2'),
      pageClassroomId: 'classroom-1',
    );

    expect(harness.join.state.isJoined, isFalse);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'the eight-hour window asks for no token, on the route the email opens',
    (tester) async {
      for (final liveState in const ['scheduled', 'preparing']) {
        final harness = _JoinAttemptHarness(liveState: liveState);
        await harness.pump(tester, withRouter: true);
        await tester.pump(const Duration(seconds: 30));

        expect(
          harness.tokenRequests,
          0,
          reason: 'no token may be asked for in $liveState',
        );
      }
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('backgrounding stops the attempt ladder (LJ-F2)', (tester) async {
    final harness = _JoinAttemptHarness(liveState: 'live');
    await harness.pump(tester);
    await tester.pump(const Duration(milliseconds: 10));

    expect(harness.tokenRequests, 1);

    _moveAppToBackground(tester);
    await tester.pump();
    final requestsWhenBackgrounded = harness.tokenRequests;

    await tester.pump(const Duration(seconds: 20));

    expect(harness.tokenRequests, requestsWhenBackgrounded);
    addTearDown(() => _moveAppToForeground(tester));
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'an opening join survives projection refresh without test keepAlive',
    (tester) async {
      final tokenGate = Completer<void>();
      final harness = _JoinAttemptHarness(
        liveState: 'opening',
        grants: true,
        tokenGate: tokenGate,
      );
      await harness.pump(tester, withRouter: true);
      await tester.pump(const Duration(milliseconds: 10));
      expect(harness.tokenRequests, 1);

      harness.entryViewGate = Completer<void>();
      await harness.poll(tester);
      await tester.pump(const Duration(seconds: 1));
      expect(harness.joinControllersCreated, 1);
      expect(harness.runtimeStops, 0);

      tokenGate.complete();
      await _flushDelivery(tester);
      expect(harness.tokenRequests, 1);
      expect(harness.runtimeStops, 0);

      harness.entryViewGate!.complete();
      await _flushDelivery(tester);
      await harness.setLiveState(tester, 'live');
      await tester.pumpAndSettle();
      expect(harness.joinControllersCreated, 1);
      expect(harness.tokenRequests, 1);
      expect(
        find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
        findsOneWidget,
      );

      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      expect(harness.runtimeStops, 1);
      expect(tester.takeException(), isNull);
    },
  );

  for (final liveState in ['opening', 'live']) {
    testWidgets(
      'a denied entry refresh releases the $liveState join and prevents retries',
      (tester) async {
        final tokenGate = liveState == 'opening' ? Completer<void>() : null;
        final harness = _JoinAttemptHarness(
          liveState: liveState,
          grants: true,
          tokenGate: tokenGate,
        );
        await harness.pump(tester, withRouter: true);
        await tester.pump(const Duration(milliseconds: 10));
        expect(harness.tokenRequests, 1);
        final request = RequestOptions(path: '/classrooms/classroom-1/entry-view');
        harness.entryViewError = DioException(
          requestOptions: request,
          response: Response(requestOptions: request, statusCode: 403),
          type: DioExceptionType.badResponse,
        );

        await harness.poll(tester);
        await _flushDelivery(tester);
        expect(find.text('Klassrummet kunde inte laddas.'), findsOneWidget);
        expect(harness.runtimeStops, 1);
        tokenGate?.complete();
        await _flushDelivery(tester);
        _evaluateJoinIntentNow(tester);
        await tester.pump(const Duration(seconds: 20));
        await tester.pump();
        expect(harness.tokenRequests, 1);
        expect(harness.joinControllersCreated, 1);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets('a live-state change restarts the ladder at once', (
    tester,
  ) async {
    final harness = _JoinAttemptHarness(liveState: 'opening');
    await harness.pump(tester);
    await tester.pump(const Duration(milliseconds: 10));

    expect(harness.tokenRequests, 1);

    await tester.pump(const Duration(seconds: 2));
    expect(harness.tokenRequests, 1);

    await harness.setLiveState(tester, 'live');

    expect(
      harness.tokenRequests,
      greaterThan(1),
      reason: 'the transition itself must re-ask, not the pending timer',
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('transient join stops after three whole attempts across polls and focus', (
    tester,
  ) async {
    final harness = _JoinAttemptHarness(liveState: 'live');
    await harness.pump(tester);
    await tester.pump(const Duration(milliseconds: 10));
    expect(harness.tokenRequests, 1);

    await tester.pump(const Duration(seconds: 5));
    await tester.pump();
    expect(harness.tokenRequests, 2);
    await tester.pump(const Duration(seconds: 9));
    expect(harness.tokenRequests, 2);
    await tester.pump(const Duration(seconds: 1));
    await tester.pump();
    expect(harness.tokenRequests, 3);
    expect(find.text('Det gick inte att gå in'), findsOneWidget);
    expect(find.byKey(const ValueKey<String>('classroom-join-retry')), findsOneWidget);

    for (var i = 0; i < 5; i++) {
      await harness.poll(tester);
      _evaluateJoinIntentNow(tester);
      await tester.pump(const Duration(seconds: 5));
    }
    _moveAppToBackground(tester);
    await tester.pump();
    _moveAppToForeground(tester);
    await tester.pump(const Duration(minutes: 3));
    expect(harness.tokenRequests, 3);
    expect(tester.takeException(), isNull);
  });

  testWidgets('initial learner token 403 is visible locally and never automatically retried', (
    tester,
  ) async {
    final observer = AuthHttpObserver();
    addTearDown(observer.dispose);
    final events = <AuthHttpEvent>[];
    final subscription = observer.events.listen(events.add);
    addTearDown(subscription.cancel);
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: const _ClassroomTestTokenStorage(),
      authObserver: observer,
    );
    client.raw.httpClientAdapter = _DeniedJoinAdapter();
    addTearDown(() => client.raw.close(force: true));
    final harness = _JoinAttemptHarness(
      liveState: 'live',
      authoritySource: LiveClassroomTransportAuthorityRepository(client),
    );
    await harness.pump(tester);
    await tester.pump(const Duration(milliseconds: 10));
    await tester.pump();
    expect(harness.tokenRequests, 1);
    expect(find.text('Det gick inte att gå in'), findsOneWidget);
    expect(find.text('Du kan inte gå in i den här livelektionen.'), findsOneWidget);
    expect(find.textContaining('authority_denied'), findsNothing);
    expect(events, isEmpty);

    await harness.poll(tester);
    _evaluateJoinIntentNow(tester);
    await tester.pump(const Duration(minutes: 3));
    expect(harness.tokenRequests, 1);
    expect(events, isEmpty);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a quota refusal opens one dialog and keeps checkout reachable after dismissal', (
    tester,
  ) async {
    final harness = _JoinAttemptHarness(
      liveState: 'live',
      failureReason: liveClassroomTransportUpgradeRequiredReason,
    );
    await harness.pump(
      tester,
      withRouter: true,
      extraOverrides: [
        membershipUpgradeOffersProvider.overrideWith((_) async => const [
          MembershipUpgradePrice(
            name: 'Medlem',
            price: '130 kr i månaden',
            checkoutInterval: 'month',
          ),
        ]),
      ],
    );
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsOneWidget);
    expect(find.textContaining('130 kr i månaden'), findsOneWidget);
    expect(find.byKey(const ValueKey('classroom-join-failure')), findsNothing);
    await tester.tap(find.text('Stäng'));
    await tester.pumpAndSettle();
    await harness.poll(tester);
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
    expect(harness.tokenRequests, 1);
    await tester.tap(find.text('Bli prenumerant'));
    await tester.pumpAndSettle();
    expect(find.text('Medlemskassan'), findsOneWidget);
    harness.authority.grants = true;
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(harness.tokenRequests, 2);
    expect(find.text('Du har använt din gratislektion'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a free member can open checkout during their first live lesson', (
    tester,
  ) async {
    final harness = _JoinAttemptHarness(liveState: 'live', grants: true);
    await harness.pump(
      tester,
      withRouter: true,
      extraOverrides: [
        routeSessionSnapshotProvider.overrideWithValue(const RouteSessionSnapshot(
          isEntryStateLoading: false,
          entryState: EntryState(
            canEnterApp: true,
            onboardingState: EntryOnboardingState.completed,
            onboardingCompleted: true,
            membershipActive: true,
            needsOnboarding: false,
            needsPayment: false,
            role: 'learner',
            membershipTier: 'free_member',
            membership: EntryMembership(
              isActive: true, lifecycleState: 'active', source: 'free', canPurchase: true,
            ),
          ),
        )),
      ],
    );
    await tester.pumpAndSettle();
    expect(harness.tokenRequests, 1);
    expect(find.byType(AlertDialog), findsNothing);
    await tester.tap(find.text('Bli prenumerant'));
    await tester.pumpAndSettle();
    expect(find.text('Medlemskassan'), findsOneWidget);
  });

  testWidgets('manual join retry refreshes the projection before renewing attempts', (
    tester,
  ) async {
    final harness = _JoinAttemptHarness(
      liveState: 'live',
      failureReason: 'live_classroom_transport.authority_denied',
    );
    await harness.pump(tester);
    await tester.pump(const Duration(milliseconds: 10));
    await tester.pump();
    final previousReads = harness.entryViewReads;
    final gate = Completer<void>();
    harness.entryViewGate = gate;
    harness.authority.grants = true;
    final retry = find.byKey(const ValueKey<String>('classroom-join-retry'));
    await tester.ensureVisible(retry);
    await tester.tap(retry);
    await tester.pump();
    expect(harness.entryViewReads, previousReads + 1);
    expect(harness.tokenRequests, 1, reason: 'fresh entry view must finish first');
    _evaluateJoinIntentNow(tester);
    await tester.pump(const Duration(seconds: 20));
    expect(harness.tokenRequests, 1);

    gate.complete();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));
    await tester.pumpAndSettle();
    expect(harness.tokenRequests, 2);
    expect(find.byKey(const ValueKey<String>('classroom-join-failure')), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a failed manual refresh keeps token retry stopped', (tester) async {
    final harness = _JoinAttemptHarness(
      liveState: 'live',
      failureReason: 'live_classroom_transport.authority_denied',
    );
    await harness.pump(tester);
    await tester.pump(const Duration(milliseconds: 10));
    await tester.pump();
    harness.entryViewError = StateError('offline');
    final retry = find.byKey(const ValueKey<String>('classroom-join-retry'));
    await tester.ensureVisible(retry);
    await tester.tap(retry);
    await tester.pumpAndSettle();
    expect(find.text('Klassrummet kunde inte laddas.'), findsOneWidget);
    expect(harness.tokenRequests, 1);
    harness.entryViewError = null;
    await harness.poll(tester);
    await tester.pump(const Duration(minutes: 2));
    expect(harness.tokenRequests, 1);
    expect(tester.takeException(), isNull);
  });

  testWidgets('live transition renews an exhausted budget only once per gathering', (
    tester,
  ) async {
    final harness = _JoinAttemptHarness(liveState: 'opening');
    await harness.pump(tester);
    await tester.pump(const Duration(seconds: 5));
    await tester.pump();
    await tester.pump(const Duration(seconds: 10));
    await tester.pump();
    expect(harness.tokenRequests, 3);

    await harness.setLiveState(tester, 'live');
    expect(harness.tokenRequests, 4);
    await tester.pump(const Duration(seconds: 5));
    await tester.pump();
    await tester.pump(const Duration(seconds: 10));
    await tester.pump();
    expect(harness.tokenRequests, 6);
    await harness.setLiveState(tester, 'opening');
    await harness.setLiveState(tester, 'live');
    await harness.poll(tester);
    await tester.pump(const Duration(minutes: 2));
    expect(harness.tokenRequests, 6);

    await harness.setGathering(tester, 'gathering-2');
    expect(harness.tokenRequests, 7);
    expect(tester.takeException(), isNull);
  });

  testWidgets('teacher going live after exhausted opening attempts admits without reload', (
    tester,
  ) async {
    final harness = _JoinAttemptHarness(liveState: 'opening');
    await harness.pump(tester);
    await tester.pump(const Duration(seconds: 5));
    await tester.pump();
    await tester.pump(const Duration(seconds: 10));
    await tester.pump();
    expect(harness.tokenRequests, 3);
    harness.authority.grants = true;
    await harness.setLiveState(tester, 'live');
    await tester.pumpAndSettle();
    expect(harness.tokenRequests, 4);
    expect(find.byKey(const ValueKey<String>('classroom-join-failure')), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a successful join renews the budget for a later lost connection', (
    tester,
  ) async {
    final harness = _JoinAttemptHarness(liveState: 'live');
    await harness.pump(tester);
    await tester.pump(const Duration(seconds: 5));
    await tester.pump();
    expect(harness.tokenRequests, 2);
    harness.authority.grants = true;
    await tester.pump(const Duration(seconds: 10));
    await tester.pumpAndSettle();
    expect(harness.tokenRequests, 3);

    harness.authority.grants = false;
    await harness.disconnect();
    await tester.pump();
    _evaluateJoinIntentNow(tester);
    await tester.pump();
    expect(harness.tokenRequests, 4);
    await tester.pump(const Duration(seconds: 5));
    await tester.pump();
    expect(harness.tokenRequests, 5);
    await tester.pump(const Duration(seconds: 10));
    await tester.pump();
    expect(harness.tokenRequests, 6);
    expect(find.text('Det gick inte att gå in'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a live transition during an attempt is retained until it completes', (
    tester,
  ) async {
    final gate = Completer<void>();
    final harness = _JoinAttemptHarness(liveState: 'opening', tokenGate: gate);
    await harness.pump(tester);
    expect(harness.tokenRequests, 1);
    await harness.setLiveState(tester, 'live');
    expect(harness.tokenRequests, 1, reason: 'attempts must not overlap');
    gate.complete();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));
    expect(harness.tokenRequests, 2, reason: 'the new live window retries immediately');
    await tester.pump(const Duration(seconds: 5));
    await tester.pump();
    await tester.pump(const Duration(seconds: 10));
    await tester.pump();
    expect(harness.tokenRequests, 4);
    await tester.pump(const Duration(minutes: 2));
    _evaluateJoinIntentNow(tester);
    expect(harness.tokenRequests, 4);
    expect(tester.takeException(), isNull);
  });

  testWidgets('an ended lesson hides stale join failure without restarting attempts', (
    tester,
  ) async {
    final harness = _JoinAttemptHarness(
      liveState: 'live',
      failureReason: 'live_classroom_transport.authority_denied',
    );
    await harness.pump(tester);
    await tester.pump(const Duration(milliseconds: 10));
    await tester.pump();
    expect(find.byKey(const ValueKey<String>('classroom-join-failure')), findsOneWidget);
    await harness.setLiveState(tester, 'ended');
    expect(find.byKey(const ValueKey<String>('classroom-join-failure')), findsNothing);
    await harness.setLiveState(tester, 'live');
    await tester.pump(const Duration(minutes: 2));
    expect(harness.tokenRequests, 1);
    expect(tester.takeException(), isNull);
  });

  testWidgets('live not ready keeps waiting calmly through three bounded inner ladders', (
    tester,
  ) async {
    final innerDelays = <Duration>[];
    final harness = _JoinAttemptHarness(
      liveState: 'opening',
      failureReason: liveClassroomTransportLiveNotReadyReason,
      joinDelay: (delay) async => innerDelays.add(delay),
    );
    await harness.pump(tester);
    await tester.pump();
    expect(harness.tokenRequests, 11);
    expect(innerDelays, hasLength(10));
    expect(innerDelays.fold(Duration.zero, (sum, delay) => sum + delay),
        const Duration(seconds: 59));
    expect(find.byKey(const ValueKey<String>('classroom-join-failure')), findsNothing);
    expect(find.byKey(const ValueKey<String>('classroom-live-transition')), findsOneWidget);

    await tester.pump(const Duration(seconds: 5));
    await tester.pump();
    expect(harness.tokenRequests, 22);
    expect(find.byKey(const ValueKey<String>('classroom-join-failure')), findsNothing);
    await tester.pump(const Duration(seconds: 10));
    await tester.pump();
    expect(harness.tokenRequests, 33);
    expect(innerDelays, hasLength(30));
    expect(find.byKey(const ValueKey<String>('classroom-join-retry')), findsOneWidget);
    expect(find.text('Det gick inte att gå in'), findsNothing);
    expect(find.text('Lektionen har inte börjat än'), findsWidgets);

    await harness.poll(tester);
    await tester.pump(const Duration(minutes: 3));
    expect(harness.tokenRequests, 33);
    harness.authority.grants = true;
    await harness.setLiveState(tester, 'live');
    await tester.pumpAndSettle();
    expect(harness.tokenRequests, 34);
    expect(find.byKey(const ValueKey<String>('classroom-join-failure')), findsNothing);
    expect(tester.takeException(), isNull);
  });


  testWidgets(
    'an ineligible live state reports once per state, on a real GoRouter',
    (tester) async {
      final sink = _RecordingJoinFunnelSink();
      final harness = _JoinAttemptHarness(
        liveState: 'scheduled',
        funnelSink: sink,
      );
      await harness.pump(tester, withRouter: true);
      await tester.pump(const Duration(milliseconds: 10));

      _evaluateJoinIntentNow(tester);
      _evaluateJoinIntentNow(tester);

      expect(harness.tokenRequests, 0);
      final scheduled = sink.blocked('join_intent.state_not_eligible');
      expect(scheduled, hasLength(1));
      expect(scheduled.single.liveState, 'scheduled');
      expect(scheduled.single.canJoinLive, true);
      expect(scheduled.single.audience, 'learner');
      expect(scheduled.single.attemptId, isNotNull);

      await harness.setLiveState(tester, 'preparing');
      final rows = sink.blocked('join_intent.state_not_eligible');
      expect(rows, hasLength(2));
      expect(rows.last.liveState, 'preparing');
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'a route naming another Classroom is a positive leaving, and says so',
    (tester) async {
      final sink = _RecordingJoinFunnelSink();
      final harness = await _pumpClassroomDeepLink(
        tester,
        initialLocation: RoutePath.classroomWithId('classroom-2'),
        pageClassroomId: 'classroom-1',
        funnelSink: sink,
      );

      expect(harness.join.state.isJoined, isFalse);
      final rows = sink.blocked('join_intent.left.navigated_away');
      expect(rows, isNotEmpty);
      expect(rows.first.classroomId, 'classroom-1');
      expect(sink.blocked('join_intent.not_attended'), isEmpty);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('a projection that has not arrived reports payload_null', (
    tester,
  ) async {
    final sink = _RecordingJoinFunnelSink();
    final completer = Completer<ClassroomEntryViewPayload>();
    await _pumpClassroomPageFuture(
      tester,
      (ref, classroomId) => completer.future,
      size: const Size(390, 900),
      funnelSink: sink,
    );

    final rows = sink.blocked('join_intent.payload_null');
    expect(rows, hasLength(1));
    expect(rows.single.liveState, isNull);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'a refusing CTA and a missing join presence are two different rows',
    (tester) async {
      final sink = _RecordingJoinFunnelSink();
      await _pumpClassroomPage(
        tester,
        _entryView(disableJoinCta: true),
        size: const Size(390, 1100),
        funnelSink: sink,
      );
      _evaluateJoinIntentNow(tester);

      final refused = sink.blocked(
        'join_intent.no_join_opportunity.can_join_live_false',
      );
      expect(refused, hasLength(1));
      expect(refused.single.liveState, 'live');
      expect(refused.single.canJoinLive, false);
      expect(refused.single.gatheringId, 'gathering-1');
      expect(
        sink.blocked('join_intent.no_join_opportunity.join_presence_null'),
        isEmpty,
      );

      await _pumpClassroomPage(
        tester,
        _entryView(omitJoinPresence: true),
        size: const Size(390, 1100),
        funnelSink: sink,
      );
      _evaluateJoinIntentNow(tester);

      final missing = sink.blocked(
        'join_intent.no_join_opportunity.join_presence_null',
      );
      expect(missing, hasLength(1));
      expect(missing.single.liveState, 'live');
      expect(missing.single.canJoinLive, false);
      expect(missing.single.gatheringId, isNull);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'an evaluation during an in-flight attempt reports on that attempt id',
    (tester) async {
      final sink = _RecordingJoinFunnelSink();
      final gate = Completer<void>();
      final harness = _JoinAttemptHarness(
        liveState: 'live',
        grants: true,
        funnelSink: sink,
        tokenGate: gate,
      );
      await harness.pump(tester);
      await tester.pump(const Duration(milliseconds: 10));

      expect(
        sink.rows.map((row) => row.event),
        contains(LiveClassroomJoinFunnelEvent.joinRequested),
      );

      _evaluateJoinIntentNow(tester);
      final inFlight = sink.blocked('join_intent.join_in_flight');
      expect(inFlight, hasLength(1));
      final requested = sink.rows.firstWhere(
        (row) => row.event == LiveClassroomJoinFunnelEvent.joinRequested,
      );
      expect(inFlight.single.attemptId, requested.attemptId);

      gate.complete();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 1));
      await tester.pumpAndSettle();
      expect(harness.tokenRequests, 1);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('a pending retry timer reports retry_timer_pending', (
    tester,
  ) async {
    final sink = _RecordingJoinFunnelSink();
    final harness = _JoinAttemptHarness(liveState: 'live', funnelSink: sink);
    await harness.pump(tester);
    await tester.pump(const Duration(milliseconds: 10));
    expect(harness.tokenRequests, 1);

    _evaluateJoinIntentNow(tester);
    final rows = sink.blocked('join_intent.retry_timer_pending');
    expect(rows, hasLength(1));
    expect(rows.single.liveState, 'live');
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'displacement reports its reason, then the standing yield',
    (tester) async {
      final sink = _RecordingJoinFunnelSink();
      final harness = _JoinAttemptHarness(
        liveState: 'live',
        grants: true,
        funnelSink: sink,
      );
      await harness.pump(tester);
      await tester.pump(const Duration(milliseconds: 10));
      await tester.pumpAndSettle();

      harness.emitDisplaced();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 1));

      _evaluateJoinIntentNow(tester);
      expect(
        sink.blocked('join_intent.displaced_reason_present'),
        hasLength(1),
      );

      _evaluateJoinIntentNow(tester);
      _evaluateJoinIntentNow(tester);
      final yielded = sink.blocked('join_intent.yielded_to_other_surface');
      expect(yielded, hasLength(1));
      expect(yielded.single.liveState, 'live');
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('a controller that cannot join reports controller_cannot_join', (
    tester,
  ) async {
    final sink = _RecordingJoinFunnelSink();
    final harness = _JoinAttemptHarness(
      liveState: 'live',
      grants: true,
      funnelSink: sink,
    );
    await harness.pump(tester);
    await tester.pump(const Duration(milliseconds: 10));
    await tester.pumpAndSettle();

    _evaluateJoinIntentNow(tester);
    final rows = sink.blocked('join_intent.controller_cannot_join');
    expect(rows, hasLength(1));
    expect(rows.single.liveState, 'live');
    expect(rows.single.canJoinLive, true);
    expect(tester.takeException(), isNull);
  });

  testWidgets('an evaluation after unmount reports not_mounted', (
    tester,
  ) async {
    final sink = _RecordingJoinFunnelSink();
    await _pumpClassroomPage(
      tester,
      _entryView(),
      size: const Size(390, 1100),
      funnelSink: sink,
    );
    final pageState = tester.state(find.byType(ClassroomPage)) as dynamic;

    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
    // ignore: avoid_dynamic_calls
    pageState.debugEvaluateJoinIntent();

    final rows = sink.blocked('join_intent.not_mounted');
    expect(rows, hasLength(1));
    expect(rows.single.liveState, 'live');
    expect(tester.takeException(), isNull);
  });

  testWidgets('a throwing funnel sink never keeps the learner out', (
    tester,
  ) async {
    final harness = _JoinAttemptHarness(
      liveState: 'live',
      grants: true,
      funnelSink: const _ExplodingJoinFunnelSink(),
    );
    await harness.pump(tester);
    await tester.pump(const Duration(milliseconds: 10));
    await tester.pumpAndSettle();

    expect(harness.tokenRequests, 1);
    expect(
      find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });


  testWidgets(
    'a pushed arrival from Home establishes the intent, and the image mounts '
    'without a gesture',
    (tester) async {
      final harness = await _pumpClassroomDeepLink(
        tester,
        initialLocation: RoutePath.login,
        size: const Size(390, 1100),
      );
      expect(harness.join.state.isJoined, isFalse);

      harness.router.pushNamed(
        AppRoute.classroom,
        pathParameters: {'classroomId': 'classroom-1'},
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 1));
      await tester.pumpAndSettle();

      expect(harness.join.state.isJoined, isTrue);
      expect(
        find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'losing focus in a visible window does not end the intent (§2.2)',
    (tester) async {
      final sink = _RecordingJoinFunnelSink();
      final harness = _JoinAttemptHarness(
        liveState: 'live',
        grants: true,
        funnelSink: sink,
      );
      await harness.pump(tester, withRouter: true);
      await tester.pump(const Duration(milliseconds: 10));
      await tester.pumpAndSettle();
      addTearDown(() => _moveAppToForeground(tester));

      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      await tester.pump();
      _evaluateJoinIntentNow(tester);

      expect(sink.blocked('join_intent.left.surface_hidden'), isEmpty);
      expect(sink.blocked('join_intent.controller_cannot_join'), isNotEmpty);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'a hidden surface ends the intent, and its return re-stands it by itself '
    '(§2.2)',
    (tester) async {
      final sink = _RecordingJoinFunnelSink();
      final harness = _JoinAttemptHarness(liveState: 'live', funnelSink: sink);
      await harness.pump(tester, withRouter: true);
      await tester.pump(const Duration(milliseconds: 10));
      expect(harness.tokenRequests, 1);
      addTearDown(() => _moveAppToForeground(tester));

      _moveAppToBackground(tester);
      await tester.pump();

      expect(sink.blocked('join_intent.left.surface_hidden'), hasLength(1));
      final requestsWhileHidden = harness.tokenRequests;
      await tester.pump(const Duration(seconds: 20));
      expect(harness.tokenRequests, requestsWhileHidden);

      _moveAppToForeground(tester);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 10));

      expect(harness.tokenRequests, greaterThan(requestsWhileHidden));
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'an inconclusive route reading never reads as absence (§2.3)',
    (tester) async {
      final sink = _RecordingJoinFunnelSink();
      await _pumpClassroomPage(
        tester,
        _entryView(liveState: 'live'),
        size: const Size(390, 1100),
        joinLive: true,
        funnelSink: sink,
      );

      expect(
        find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
        findsOneWidget,
      );
      expect(
        sink.rows.where(
          (row) =>
              (row.failureReasonCode ?? '').startsWith('join_intent.left.'),
        ),
        isEmpty,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'a displaced surface recovers by itself, without an act from her (LE-F2)',
    (tester) async {
      final sink = _RecordingJoinFunnelSink();
      final harness = _JoinAttemptHarness(
        liveState: 'live',
        grants: true,
        funnelSink: sink,
      );
      await harness.pump(tester);
      await tester.pump(const Duration(milliseconds: 10));
      await tester.pumpAndSettle();
      expect(harness.tokenRequests, 1);

      harness.emitDisplaced();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 1));
      _evaluateJoinIntentNow(tester);
      expect(
        sink.blocked('join_intent.displaced_reason_present'),
        hasLength(1),
      );
      expect(harness.tokenRequests, 1);

      await tester.pump(const Duration(minutes: 2));
      await tester.pump(const Duration(milliseconds: 10));
      await tester.pumpAndSettle();
      expect(harness.tokenRequests, greaterThan(1));
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('Authorized Courses preserve meaning across responsive layouts', (
    tester,
  ) async {
    final payload = _entryView();

    await _pumpClassroomPage(tester, payload, size: const Size(390, 900));
    expect(find.text('Kurser'), findsOneWidget);
    expect(find.text('Course One'), findsOneWidget);
    expect(find.text('Lesson One'), findsNothing);
    expect(find.text('Introduktion'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('classroom-authorized-courses')),
      findsOneWidget,
    );

    await _pumpClassroomPage(tester, payload, size: const Size(1180, 900));
    expect(find.text('Kurser'), findsOneWidget);
    expect(find.text('Course Two'), findsOneWidget);
    expect(find.text('Lesson Two'), findsNothing);
    expect(find.text('Steg 1'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('classroom-authorized-courses')),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('Course Material renders a calm two-section library', (
    tester,
  ) async {
    await _pumpClassroomPage(
      tester,
      _entryView(courseMaterial: _courseMaterial()),
      size: const Size(820, 1100),
    );

    expect(
      find.byKey(const ValueKey<String>('classroom-course-material')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('course-material-teacher-section')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('course-material-lesson-section')),
      findsNothing,
    );
    expect(find.text('Material från din lärare'), findsNothing);
    expect(find.text('Material från dina upplåsta lektioner'), findsNothing);
    expect(find.text('Practice'), findsOneWidget);
    expect(find.text('Workbook'), findsOneWidget);
    expect(find.text('A gentle guide.'), findsOneWidget);
    expect(find.text('Dokument'), findsOneWidget);
    expect(find.text('Version 2'), findsOneWidget);
    expect(find.text('Nytt'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('course-material-unread-material-1')),
      findsOneWidget,
    );
    expect(
      find.text('Inget upplåst lektionsmaterial här ännu.'),
      findsNothing,
    );
    expect(find.textContaining('storage'), findsNothing);
    expect(find.textContaining('provider'), findsNothing);
    expect(find.textContaining('material-version-1'), findsNothing);
    expect(find.textContaining('/course-material/'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Course Material download action starts authenticated download', (
    tester,
  ) async {
    final repository = _RecordingClassroomEntryViewRepository();
    final downloads = _RecordingAuthenticatedDownloadService();
    await _pumpClassroomPage(
      tester,
      _entryView(courseMaterial: _courseMaterial()),
      size: const Size(390, 1100),
      repositoryOverride: repository,
      downloadServiceOverride: downloads,
    );

    final downloadButton = find.byKey(
      const ValueKey<String>('course-material-download-material-1'),
    );
    await tester.ensureVisible(downloadButton);
    await tester.pumpAndSettle();
    expect(
      find.descendant(of: downloadButton, matching: find.text('Ladda ner')),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: downloadButton,
        matching: find.byIcon(Icons.download_rounded),
      ),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('course-material-open-material-1')),
      findsNothing,
    );

    await tester.tap(downloadButton);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));

    expect(repository.fetchedEndpoints, isEmpty);
    expect(downloads.requests, [
      const _DownloadRequest(
        endpoint: '/classrooms/classroom-1/course-material/material-1/download',
        suggestedName: 'Workbook',
      ),
    ]);
    expect(find.text('Nedladdningen har startat.'), findsOneWidget);
    expect(find.text('Material öppnat.'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Course Material download failure keeps Classroom language', (
    tester,
  ) async {
    final repository = _RecordingClassroomEntryViewRepository();
    final downloads = _RecordingAuthenticatedDownloadService(
      failDownloads: true,
    );
    await _pumpClassroomPage(
      tester,
      _entryView(courseMaterial: _courseMaterial()),
      size: const Size(390, 1100),
      repositoryOverride: repository,
      downloadServiceOverride: downloads,
    );

    final downloadButton = find.byKey(
      const ValueKey<String>('course-material-download-material-1'),
    );
    await tester.ensureVisible(downloadButton);
    await tester.pumpAndSettle();
    await tester.tap(downloadButton);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));

    expect(repository.fetchedEndpoints, isEmpty);
    expect(downloads.requests, [
      const _DownloadRequest(
        endpoint: '/classrooms/classroom-1/course-material/material-1/download',
        suggestedName: 'Workbook',
      ),
    ]);
    expect(find.text('Kunde inte starta nedladdningen.'), findsOneWidget);
    expect(find.text('Material öppnat.'), findsNothing);
    expect(find.textContaining('provider'), findsNothing);
    expect(find.textContaining('storage'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Course Material keeps empty and responsive states stable', (
    tester,
  ) async {
    final payload = _entryView(
      courseMaterial: const ClassroomCourseMaterial(
        state: 'empty',
        visibility: 'visible',
        reasonCode: 'course_material_empty',
        unreadCount: 0,
        items: [],
      ),
    );

    await _pumpClassroomPage(tester, payload, size: const Size(390, 900));
    expect(find.text('Material från din lärare'), findsNothing);
    expect(find.text('Inget material från läraren ännu.'), findsOneWidget);
    expect(find.text('Material från dina upplåsta lektioner'), findsNothing);

    await _pumpClassroomPage(tester, payload, size: const Size(1180, 900));
    expect(find.text('Material från din lärare'), findsNothing);
    expect(find.text('Inget material från läraren ännu.'), findsOneWidget);
    expect(find.text('Material från dina upplåsta lektioner'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Replay renders published memories without provider internals', (
    tester,
  ) async {
    AveliObservability.resetForTesting();
    await _pumpClassroomPage(
      tester,
      _entryView(replay: _replay()),
      size: const Size(820, 1200),
    );

    expect(
      find.byKey(const ValueKey<String>('classroom-replay')),
      findsOneWidget,
    );
    expect(find.text('First Replay'), findsOneWidget);
    expect(find.text('A quiet return to the first gathering.'), findsOneWidget);
    expect(find.text('Video'), findsNothing);
    expect(find.textContaining('Inspelad'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('replay-thumb-replay-1')),
      findsNothing,
    );
    expect(find.textContaining('Publicerad'), findsNothing);
    expect(
      find.byKey(const ValueKey<String>('replay-open-replay-1')),
      findsOneWidget,
    );
    expect(find.textContaining('recording-artifact-1'), findsNothing);
    expect(find.textContaining('media-asset-1'), findsNothing);
    expect(find.textContaining('/replay/replay-1/media'), findsNothing);
    expect(find.textContaining('provider'), findsNothing);
    expect(find.textContaining('storage'), findsNothing);
    final eventNames = AveliObservability.eventsSnapshot()
        .map((event) => event['event_name'])
        .toList();
    expect(eventNames, contains('learner_replay_transition_started'));
    expect(eventNames, contains('learner_replay_available'));
    expect(tester.takeException(), isNull);
  });

  testWidgets('Replay tap re-reads the projection and opens the player', (
    tester,
  ) async {
    Uri? handed;
    overrideReplayPlayerSurfaceForTesting((uri, title) {
      handed = uri;
      return const SizedBox(
        key: ValueKey<String>('replay-player-placeholder'),
      );
    });
    addTearDown(() => overrideReplayPlayerSurfaceForTesting(null));

    final repository = _RecordingClassroomEntryViewRepository()
      ..replayProjection = _replay(playbackToken: 'proof-fixture');
    await _pumpClassroomPage(
      tester,
      _entryView(replay: _replay()),
      size: const Size(390, 1200),
      repositoryOverride: repository,
    );

    final openButton = find.byKey(
      const ValueKey<String>('replay-open-replay-1'),
    );
    await tester.ensureVisible(openButton);
    await tester.pumpAndSettle();
    await tester.tap(openButton);
    await tester.pumpAndSettle();

    expect(repository.fetchReplayProjectionCalls, 1);
    expect(repository.fetchedEndpoints, isEmpty);
    expect(
      find.byKey(const ValueKey<String>('replay-player-placeholder')),
      findsOneWidget,
    );
    expect(handed, isNotNull);
    expect(handed!.path, '/classrooms/classroom-1/replay/replay-1/media');
    expect(handed!.queryParameters['replay_token'], 'proof-fixture');
    expect(find.text('Återblicken öppnades.'), findsOneWidget);
    expect(find.textContaining('proof-fixture'), findsNothing);
    expect(find.textContaining('replay_token'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  for (final width in [390.0, 1180.0]) {
    testWidgets('Replay has one open action per item at width $width', (
      tester,
    ) async {
      final repository = _RecordingClassroomEntryViewRepository();
      await _pumpClassroomPage(
        tester,
        _entryView(replay: _twoReplays()),
        size: Size(width, 1400),
        repositoryOverride: repository,
      );
      final replays = find.byKey(const ValueKey('classroom-replay'));
      expect(
        find.descendant(of: replays, matching: find.byType(TextButton)),
        findsNWidgets(2),
      );
      expect(find.byKey(const ValueKey('replay-thumb-replay-1')), findsNothing);
      final icon = find
          .descendant(
            of: replays,
            matching: find.byIcon(Icons.videocam_outlined),
          )
          .first;
      await tester.ensureVisible(icon);
      await tester.tap(icon);
      await tester.pump();
      expect(repository.fetchReplayProjectionCalls, 0);
      expect(tester.takeException(), isNull);
    });
  }

  for (final nextIndex in [0, 1]) {
    testWidgets(
      'Replay ignores rapid ${nextIndex == 0 ? "duplicate" : "different"} opens until player disposal',
      (tester) async {
        final harness = await _mountReplayRace(tester);
        harness.opens.first();
        harness.opens[nextIndex]();
        await tester.pump();
        expect(harness.repository.fetchReplayProjectionCalls, 1);
        expect(find.text('Öppnar…'), findsOneWidget);
        for (final id in ['replay-1', 'replay-2']) {
          expect(
            tester
                .widget<TextButton>(find.byKey(ValueKey('replay-open-$id')))
                .onPressed,
            isNull,
          );
        }
        harness.pending.complete(_twoReplays(playbackToken: 'fresh-fixture'));
        await tester.pumpAndSettle();
        expect(harness.opened, [
          '/classrooms/classroom-1/replay/replay-1/media',
        ]);
        expect(
          find.byType(_ReplayEngineProbe, skipOffstage: false),
          findsOneWidget,
        );
        harness.opens[1]();
        await tester.pump();
        expect(harness.repository.fetchReplayProjectionCalls, 1);

        Navigator.of(tester.element(find.byType(_ReplayEngineProbe))).pop();
        await tester.pump();
        expect(harness.disposed, hasLength(1));
        harness.opens[1]();
        expect(harness.repository.fetchReplayProjectionCalls, 1);
        await tester.pumpAndSettle();
        harness.repository.replayProjectionPending = null;
        harness.repository.replayProjection = _twoReplays(
          playbackToken: 'new-fixture',
        );
        tester
            .widget<TextButton>(
              find.byKey(const ValueKey('replay-open-replay-2')),
            )
            .onPressed!();
        await tester.pumpAndSettle();
        expect(harness.repository.fetchReplayProjectionCalls, 2);
        expect(
          harness.opened.last,
          '/classrooms/classroom-1/replay/replay-2/media',
        );
        expect(harness.opened, hasLength(2));
        expect(
          find.byType(_ReplayEngineProbe, skipOffstage: false),
          findsOneWidget,
        );
        await tester.pumpWidget(const SizedBox.shrink());
        expect(harness.disposed, hasLength(2));
        expect(tester.takeException(), isNull);
      },
    );
  }

  for (final fails in [false, true]) {
    testWidgets(
      'Replay ignores a late ${fails ? "failure" : "success"} after navigation',
      (tester) async {
        final harness = await _mountReplayRace(tester);
        final navigator = Navigator.of(
          tester.element(find.byKey(const ValueKey('replay-open-replay-1'))),
        );
        harness.opens.first();
        await tester.pump();
        unawaited(
          navigator.push<void>(
            MaterialPageRoute(
              builder: (_) => const Scaffold(body: Text('Another page')),
            ),
          ),
        );
        await tester.pumpAndSettle();
        if (fails) {
          harness.pending.completeError(StateError('private response'));
        } else {
          harness.pending.complete(_twoReplays(playbackToken: 'fresh-fixture'));
        }
        await tester.pumpAndSettle();
        expect(find.text('Another page'), findsOneWidget);
        expect(harness.opened, isEmpty);
        expect(find.byType(SnackBar), findsNothing);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets('Replay ignores completion after the classroom is disposed', (
    tester,
  ) async {
    final harness = await _mountReplayRace(tester);
    harness.opens.first();
    await tester.pump();
    await tester.pumpWidget(const SizedBox.shrink());
    harness.pending.complete(_twoReplays(playbackToken: 'fresh-fixture'));
    await tester.pumpAndSettle();
    expect(harness.opened, isEmpty);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Replay can retry after a failed projection read', (
    tester,
  ) async {
    final harness = await _mountReplayRace(tester);
    harness.opens.first();
    await tester.pump();
    harness.pending.completeError(StateError('private response'));
    await tester.pumpAndSettle();
    expect(find.text('Återblicken kunde inte öppnas.'), findsOneWidget);
    expect(find.textContaining('private response'), findsNothing);
    harness.repository.replayProjectionPending = null;
    harness.repository.replayProjection = _twoReplays(
      playbackToken: 'new-fixture',
    );
    tester
        .widget<TextButton>(find.byKey(const ValueKey('replay-open-replay-2')))
        .onPressed!();
    await tester.pumpAndSettle();
    expect(harness.repository.fetchReplayProjectionCalls, 2);
    expect(harness.opened, ['/classrooms/classroom-1/replay/replay-2/media']);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Replay releases its engine when another route covers the player',
    (tester) async {
      final harness = await _mountReplayRace(tester);
      harness.opens.first();
      await tester.pump();
      harness.pending.complete(_twoReplays(playbackToken: 'fresh-fixture'));
      await tester.pumpAndSettle();
      final navigator = Navigator.of(
        tester.element(find.byType(_ReplayEngineProbe)),
      );
      unawaited(
        navigator.push<void>(
          MaterialPageRoute(
            builder: (_) => const Scaffold(body: Text('Another page')),
          ),
        ),
      );
      await tester.pump();
      expect(harness.disposed, hasLength(1));
      expect(
        find.byType(_ReplayEngineProbe, skipOffstage: false),
        findsNothing,
      );
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('Replay tap without a proof in the fresh read says so, calmly', (
    tester,
  ) async {
    overrideReplayPlayerSurfaceForTesting(
      (uri, title) => const SizedBox(
        key: ValueKey<String>('replay-player-placeholder'),
      ),
    );
    addTearDown(() => overrideReplayPlayerSurfaceForTesting(null));

    final repository = _RecordingClassroomEntryViewRepository()
      ..replayProjection = _replay();
    await _pumpClassroomPage(
      tester,
      _entryView(replay: _replay()),
      size: const Size(390, 1200),
      repositoryOverride: repository,
    );

    final openButton = find.byKey(
      const ValueKey<String>('replay-open-replay-1'),
    );
    await tester.ensureVisible(openButton);
    await tester.pumpAndSettle();
    await tester.tap(openButton);
    await tester.pumpAndSettle();

    expect(repository.fetchReplayProjectionCalls, 1);
    expect(
      find.byKey(const ValueKey<String>('replay-player-placeholder')),
      findsNothing,
    );
    expect(
      find.text(
        'Återblicken kunde inte öppnas just nu – försök igen om en stund.',
      ),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Replay renders calm non-published states without raw state names',
    (tester) async {
      const states = <String, String>{
        'pending': 'Återblicken förbereds',
        'processing': 'Återblicken förbereds',
        'unavailable': 'Återblicken är inte tillgänglig ännu',
        'hidden': 'Återblicken visas inte just nu',
        'archived': 'Återblicken finns inte i klassrummet',
        'removed': 'Återblicken är inte längre tillgänglig',
      };

      for (final entry in states.entries) {
        AveliObservability.resetForTesting();
        await _pumpClassroomPage(
          tester,
          _entryView(
            replay: _replay(
              state: entry.key,
              items: const [],
              pendingCount: entry.key == 'pending' ? 1 : 0,
            ),
          ),
          size: const Size(390, 1000),
        );

        expect(
          find.byKey(const ValueKey<String>('classroom-replay')),
          findsOneWidget,
        );
        expect(find.text(entry.value), findsOneWidget);
        expect(find.text(entry.key), findsNothing);
        if (entry.key == 'pending') {
          expect(find.textContaining('Klassrummet minns'), findsOneWidget);
        } else {
          expect(find.textContaining('Klassrummet minns'), findsNothing);
        }
        expect(find.textContaining('provider'), findsNothing);
        expect(find.textContaining('storage'), findsNothing);
        expect(find.textContaining('recording'), findsNothing);
        expect(find.textContaining('artifact'), findsNothing);
        final eventNames = AveliObservability.eventsSnapshot()
            .map((event) => event['event_name'])
            .toList();
        expect(eventNames, contains('learner_replay_transition_started'));
        expect(
          eventNames,
          contains(
            entry.key == 'pending' || entry.key == 'processing'
                ? 'learner_replay_pending'
                : 'learner_replay_unavailable',
          ),
        );
        expect(tester.takeException(), isNull);
      }
    },
  );

  testWidgets('Replay dates the memory by when it was recorded', (
    tester,
  ) async {
    AveliObservability.resetForTesting();
    await _pumpClassroomPage(
      tester,
      _entryView(
        replay: _replay(
          items: [
            ClassroomReplayItem(
              replayId: 'replay-helande-farger',
              recordingArtifactId: 'recording-artifact-1',
              title: 'Helande färger',
              description: null,
              displayOrder: 0,
              mediaAssetId: 'media-asset-1',
              mediaType: 'video',
              playbackEndpoint:
                  '/classrooms/classroom-1/replay/replay-helande-farger/media',
              playbackToken: null,
              publishedAt: '2026-09-08T18:00:05',
            ),
          ],
        ),
      ),
      size: const Size(820, 1200),
    );

    expect(find.text('Helande färger'), findsOneWidget);
    expect(find.text('Inspelad 8 september 2026 kl. 18:00'), findsOneWidget);
    expect(find.textContaining('Publicerad'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Replay pill reads the recording instant as sent', (
    tester,
  ) async {
    AveliObservability.resetForTesting();
    await _pumpClassroomPage(
      tester,
      _entryView(
        replay: _replay(
          items: [
            ClassroomReplayItem(
              replayId: 'replay-helande-farger',
              recordingArtifactId: 'recording-artifact-1',
              title: 'Helande färger',
              description: null,
              displayOrder: 0,
              mediaAssetId: 'media-asset-1',
              mediaType: 'video',
              playbackEndpoint:
                  '/classrooms/classroom-1/replay/replay-helande-farger/media',
              playbackToken: null,
              publishedAt: '2026-09-08T16:00:05Z',
            ),
          ],
        ),
      ),
      size: const Size(820, 1200),
    );

    expect(
      find.textContaining('Inspelad 8 september 2026 kl.'),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('Only the replay pill is dated by the recording', (
    tester,
  ) async {
    AveliObservability.resetForTesting();
    await _pumpClassroomPage(
      tester,
      _entryView(replay: _replay(), courseMaterial: _courseMaterial()),
      size: const Size(820, 1600),
    );

    expect(find.textContaining('Inspelad'), findsOneWidget);
    expect(find.textContaining('Uppdaterad'), findsWidgets);
    expect(find.textContaining('Publicerad'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Replay preserves meaning across responsive layouts', (
    tester,
  ) async {
    final payload = _entryView(replay: _replay());

    await _pumpClassroomPage(tester, payload, size: const Size(390, 1000));
    expect(find.text('First Replay'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('classroom-replay')),
      findsOneWidget,
    );

    await _pumpClassroomPage(tester, payload, size: const Size(1180, 1000));
    expect(find.text('First Replay'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('classroom-replay')),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Conversation renders timeline and unread state without pin labels or leakage',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(),
        size: const Size(820, 1300),
      );

      expect(
        find.byKey(const ValueKey<String>('classroom-conversation')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('conversation-pinned')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('conversation-timeline')),
        findsOneWidget,
      );
      expect(find.text('Fäst i samtalet'), findsNothing);
      expect(find.text('Fäst'), findsNothing);
      expect(find.text('2 nya reflektioner'), findsOneWidget);
      expect(
        find.text('Vad tar du med dig från veckans samling?'),
        findsOneWidget,
      );
      expect(find.text('Jag vill öva långsammare andetag.'), findsOneWidget);
      expect(find.text('Läraren Lo'), findsWidgets);
      expect(find.text('Eleven Rut'), findsOneWidget);
      final timelineAvatar = tester.widget<AppAvatar>(
        find.byKey(
          const ValueKey<String>('conversation-message-avatar-message-2'),
        ),
      );
      expect(timelineAvatar.url, isNull);
      expect(find.text('Deltagare'), findsNothing);
      expect(find.text('Tidigare deltagare'), findsNothing);
      expect(find.textContaining('conversation-1'), findsNothing);
      expect(find.textContaining('message-1'), findsNothing);
      expect(find.textContaining('accepted'), findsNothing);
      expect(find.textContaining('moderation'), findsNothing);
      expect(find.textContaining('Conversation Health'), findsNothing);
      expect(find.textContaining('AI'), findsNothing);
      expect(find.textContaining('provider'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  for (final viewport in <String, Size>{
    'desktop': const Size(1180, 1000),
    'mobile': const Size(390, 900),
  }.entries) {
    testWidgets(
      'Conversation shows four messages without pin labels or duplicate history on ${viewport.key}',
      (tester) async {
        final messages = List.generate(12, (index) {
          final sequence = index + 1;
          return ClassroomConversationMessage(
            messageId: 'window-history-$sequence',
            threadId: 'thread-1',
            messageSequence: sequence,
            authorSubjectId: 'teacher-subject',
            authorState: 'active',
            lifecycleStatus: 'accepted',
            visibility: 'visible',
            messageBody: 'Reflektion $sequence.',
            pinned: sequence <= 6,
            createdAt: '2026-07-02T10:00:00Z',
            updatedAt: '2026-07-02T10:00:00Z',
            authorDisplayName: 'Läraren Lo',
          );
        });
        await _pumpClassroomPage(
          tester,
          _entryView(),
          size: viewport.value,
          repositoryOverride: _RecordingClassroomEntryViewRepository(
            conversation: _conversationProjection(
              messages: messages,
              pinnedMessages: messages.take(6).toList(),
            ),
          ),
        );

        final window = find.byKey(
          const ValueKey<String>('conversation-message-window'),
        );
        final timeline = find.byKey(
          const ValueKey<String>('conversation-timeline'),
        );
        final composer = find.byKey(
          const ValueKey<String>('conversation-composer'),
        );
        await tester.ensureVisible(window);
        await tester.pumpAndSettle();

        final scrollable = find.descendant(
          of: window,
          matching: find.byType(Scrollable),
        );
        expect(scrollable, findsOneWidget);
        expect(
          find.descendant(of: scrollable, matching: timeline),
          findsOneWidget,
        );
        expect(find.text('Fäst i samtalet'), findsNothing);
        expect(find.text('Fäst'), findsNothing);
        for (var sequence = 1; sequence <= messages.length; sequence++) {
          expect(find.text('Reflektion $sequence.'), findsOneWidget);
        }

        final windowRect = tester.getRect(window);
        final composerRect = tester.getRect(composer);
        expect(windowRect.height, lessThanOrEqualTo(350));
        expect(
          composerRect.top - windowRect.bottom,
          inInclusiveRange(0, 24),
          reason: 'Pinned history must not push the composer down the page.',
        );

        final newest = find.descendant(
          of: timeline,
          matching: find.byKey(
            const ValueKey<String>('conversation-message-window-history-12'),
          ),
        );
        final oldest = find.descendant(
          of: timeline,
          matching: find.byKey(
            const ValueKey<String>('conversation-message-window-history-1'),
          ),
        );
        final newestRect = tester.getRect(newest);
        expect(windowRect.inflate(0.5).contains(newestRect.topLeft), isTrue);
        expect(
          windowRect.inflate(0.5).contains(newestRect.bottomRight),
          isTrue,
        );
        expect(windowRect.overlaps(tester.getRect(oldest)), isFalse);

        final messageCards = find.descendant(
          of: window,
          matching: find.byWidgetPredicate((widget) {
            final key = widget.key;
            return key is ValueKey<String> &&
                key.value.startsWith('conversation-message-window-history-');
          }),
        );
        int visibleMessageCount() => messageCards.evaluate().where((element) {
          final cardRect = tester.getRect(find.byWidget(element.widget));
          return windowRect.overlaps(cardRect);
        }).length;

        expect(visibleMessageCount(), inInclusiveRange(1, 4));

        await tester.drag(scrollable, const Offset(0, 2500));
        await tester.pumpAndSettle();

        final oldestRect = tester.getRect(oldest);
        expect(windowRect.inflate(0.5).contains(oldestRect.topLeft), isTrue);
        expect(
          windowRect.inflate(0.5).contains(oldestRect.bottomRight),
          isTrue,
        );
        expect(windowRect.overlaps(tester.getRect(newest)), isFalse);
        expect(visibleMessageCount(), inInclusiveRange(1, 4));
        expect(tester.getRect(window), windowRect);
        expect(tester.getRect(composer), composerRect);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'Conversation without author display renders exactly today\'s labels',
    (tester) async {
      final repository = _RecordingClassroomEntryViewRepository(
        conversation: _conversationProjection(
          messages: const [
            ClassroomConversationMessage(
              messageId: 'message-legacy',
              threadId: 'thread-1',
              messageSequence: 1,
              authorSubjectId: 'subject-1',
              authorState: 'active',
              lifecycleStatus: 'accepted',
              visibility: 'visible',
              messageBody: 'En äldre payload.',
              pinned: false,
              createdAt: '2026-07-02T10:00:00Z',
              updatedAt: '2026-07-02T10:00:00Z',
            ),
          ],
          pinnedMessages: const [],
        ),
      );
      await _pumpClassroomPage(
        tester,
        _entryView(),
        size: const Size(820, 1300),
        repositoryOverride: repository,
      );

      expect(find.text('Deltagare'), findsOneWidget);
      expect(
        find.byKey(
          const ValueKey<String>('conversation-message-avatar-message-legacy'),
        ),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    },
  );

  for (final author in <(String, String?, bool)>[
    ('active', 'subject-1', true),
    ('active', null, false),
    ('active', '   ', false),
    ('tombstoned', null, false),
    ('tombstoned', 'subject-1', false),
  ]) {
    testWidgets('resting conversation author window $author', (
      tester,
    ) async {
      final api = _FakeProfileWindowApi();
      final repository = _RecordingClassroomEntryViewRepository(
        conversation: _conversationProjection(
          messages: [
            ClassroomConversationMessage(
              messageId: 'window-subject',
              threadId: 'thread-1',
              messageSequence: 1,
              authorSubjectId: author.$2,
              authorState: author.$1,
              lifecycleStatus: 'accepted',
              visibility: 'visible',
              messageBody: 'Den levererade reflektionen.',
              pinned: false,
              createdAt: '2026-07-02T10:00:00Z',
              updatedAt: '2026-07-02T10:00:00Z',
              authorDisplayName: author.$1 == 'tombstoned'
                  ? 'Borttaget konto'
                  : 'Eleven Rut',
            ),
          ],
          pinnedMessages: const [],
        ),
      );
      await _pumpClassroomPage(
        tester,
        _entryView(),
        size: const Size(820, 1300),
        repositoryOverride: repository,
        extraOverrides: [
          ...windowReadOverrides(),
          profileWindowApiProvider.overrideWithValue(api),
          profileWindowAvailableProvider.overrideWithValue(true),
        ],
      );
      final avatar = find.byKey(
        const ValueKey<String>('conversation-message-avatar-window-subject'),
      );
      await tester.ensureVisible(avatar);
      await tester.pumpAndSettle();
      final trigger = find.byKey(
        const ValueKey<String>('profile-window-trigger-subject-1'),
      );
      if (author.$3) {
        final data = tester.getSemantics(trigger).getSemanticsData();
        expect(data.label, 'Eleven Rut');
        expect(data.flagsCollection.isButton, isTrue);
        expect(data.flagsCollection.isFocused, isNot(Tristate.none));
        expect(data.hasAction(SemanticsAction.tap), isTrue);
      } else {
        expect(trigger, findsNothing);
      }
      final readCount = repository.markReadCount;
      final originalRoute = ModalRoute.of(tester.element(avatar));
      await tester.tap(avatar);
      await tester.pumpAndSettle();
      expect(api.fetched, author.$3 ? <String>['subject-1'] : isEmpty);
      expect(repository.postedMessages, isEmpty);
      expect(repository.markReadCount, readCount);
      if (author.$3) {
        expect(find.byKey(const ValueKey<String>('profile-window')), findsOneWidget);
        await tester.binding.handlePopRoute();
        await tester.pumpAndSettle();
      } else {
        expect(find.byKey(const ValueKey<String>('profile-window')), findsNothing);
      }
      expect(originalRoute?.isCurrent, isTrue);
      expect(find.text('Den levererade reflektionen.'), findsOneWidget);
      expect(repository.postedMessages, isEmpty);
      expect(repository.markReadCount, readCount);
    });
  }

  testWidgets('Conversation renders a tombstoned author anonymized', (
    tester,
  ) async {
    final repository = _RecordingClassroomEntryViewRepository(
      conversation: _conversationProjection(
        messages: const [
          ClassroomConversationMessage(
            messageId: 'message-tomb',
            threadId: 'thread-1',
            messageSequence: 1,
            authorSubjectId: null,
            authorState: 'tombstoned',
            lifecycleStatus: 'accepted',
            visibility: 'visible',
            messageBody: 'Jag skrev det här.',
            pinned: false,
            createdAt: '2026-07-02T10:00:00Z',
            updatedAt: '2026-07-02T10:00:00Z',
            authorDisplayName: 'Borttaget konto',
          ),
        ],
        pinnedMessages: const [],
      ),
    );
    await _pumpClassroomPage(
      tester,
      _entryView(),
      size: const Size(820, 1300),
      repositoryOverride: repository,
    );

    expect(find.text('Borttaget konto'), findsOneWidget);
    expect(find.text('Jag skrev det här.'), findsOneWidget);
    expect(find.text('Tidigare deltagare'), findsNothing);
    final avatar = tester.widget<AppAvatar>(
      find.byKey(
        const ValueKey<String>('conversation-message-avatar-message-tomb'),
      ),
    );
    expect(avatar.url, isNull);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Conversation posting submits backend message intent', (
    tester,
  ) async {
    final repository = _RecordingClassroomEntryViewRepository();
    await _pumpClassroomPage(
      tester,
      _entryView(),
      size: const Size(390, 1300),
      repositoryOverride: repository,
    );

    final input = find.byKey(
      const ValueKey<String>('conversation-message-input'),
    );
    await tester.ensureVisible(input);
    await tester.pumpAndSettle();
    await tester.enterText(input, 'A careful reflection.');
    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('conversation-post-button')),
    );
    await tester.pumpAndSettle();
    await tester.tap(
      find.byKey(const ValueKey<String>('conversation-post-button')),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));

    expect(repository.postedMessages, ['A careful reflection.']);
    expect(find.text('A careful reflection.'), findsOneWidget);
    expect(find.text('Reflektion delad.'), findsOneWidget);
    expect(find.textContaining('typing'), findsNothing);
    expect(find.textContaining('seen by'), findsNothing);
    expect(find.textContaining('like'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Conversation read state is updated through backend intent', (
    tester,
  ) async {
    final repository = _RecordingClassroomEntryViewRepository();
    await _pumpClassroomPage(
      tester,
      _entryView(),
      size: const Size(390, 1300),
      repositoryOverride: repository,
    );

    final markRead = find.byKey(
      const ValueKey<String>('conversation-mark-read'),
    );
    await tester.ensureVisible(markRead);
    await tester.pumpAndSettle();
    await tester.tap(markRead);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));

    expect(repository.markReadCount, 1);
    expect(find.text('Samtalet är läst'), findsOneWidget);
    expect(find.text('2 nya reflektioner'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Conversation lifecycle states render calmly without raw states',
    (tester) async {
      final repository = _RecordingClassroomEntryViewRepository(
        conversation: _conversationProjection(
          unreadCount: 0,
          pinnedMessages: const [],
          messages: const [
            ClassroomConversationMessage(
              messageId: 'message-redacted',
              threadId: 'thread-1',
              messageSequence: 1,
              authorSubjectId: 'subject-1',
              authorState: 'active',
              lifecycleStatus: 'redacted',
              visibility: 'redacted',
              messageBody: null,
              pinned: false,
              createdAt: '2026-07-02T10:00:00Z',
              updatedAt: '2026-07-02T10:00:00Z',
            ),
            ClassroomConversationMessage(
              messageId: 'message-deleted',
              threadId: 'thread-1',
              messageSequence: 2,
              authorSubjectId: null,
              authorState: 'tombstoned',
              lifecycleStatus: 'deleted',
              visibility: 'deleted',
              messageBody: null,
              pinned: false,
              createdAt: '2026-07-02T10:05:00Z',
              updatedAt: '2026-07-02T10:05:00Z',
            ),
            ClassroomConversationMessage(
              messageId: 'message-teacher-only',
              threadId: 'thread-1',
              messageSequence: 3,
              authorSubjectId: 'teacher-subject',
              authorState: 'active',
              lifecycleStatus: 'hidden',
              visibility: 'teacher_only',
              messageBody: 'En reflektion för lärarvyn.',
              pinned: false,
              createdAt: '2026-07-02T10:10:00Z',
              updatedAt: '2026-07-02T10:10:00Z',
            ),
          ],
        ),
      );
      await _pumpClassroomPage(
        tester,
        _entryView(),
        size: const Size(820, 1300),
        repositoryOverride: repository,
      );

      expect(find.text('En reflektion visas inte längre.'), findsOneWidget);
      expect(find.text('En reflektion har tagits bort.'), findsOneWidget);
      expect(find.text('En reflektion för lärarvyn.'), findsOneWidget);
      expect(find.text('Visas i lärarvyn'), findsOneWidget);
      expect(find.text('redacted'), findsNothing);
      expect(find.text('deleted'), findsNothing);
      expect(find.text('hidden'), findsNothing);
      expect(find.textContaining('moderation'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('Conversation recovery keeps learners in the Classroom', (
    tester,
  ) async {
    final repository = _RecordingClassroomEntryViewRepository(
      fetchConversationFailuresRemaining: 1,
    );

    await _pumpClassroomPage(
      tester,
      _entryView(),
      size: const Size(390, 1300),
      repositoryOverride: repository,
    );

    final conversation = find.byKey(
      const ValueKey<String>('classroom-conversation'),
    );
    await tester.ensureVisible(conversation);
    await tester.pumpAndSettle();

    expect(repository.fetchConversationCalls, 1);
    expect(find.text('Samtalet kunde inte visas just nu.'), findsOneWidget);
    expect(
      find.text('Klassrummet finns kvar. Försök igen när du vill.'),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('conversation-retry-button')),
      findsOneWidget,
    );
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('transport', findRichText: true), findsNothing);
    expect(find.textContaining('storage', findRichText: true), findsNothing);

    await tester.tap(
      find.byKey(const ValueKey<String>('conversation-retry-button')),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));
    await tester.pumpAndSettle();

    expect(repository.fetchConversationCalls, 2);
    expect(find.text('Samtalet kunde inte visas just nu.'), findsNothing);
    expect(find.text('Vad tar du med dig från veckans samling?'), findsWidgets);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('transport', findRichText: true), findsNothing);
    expect(tester.takeException(), isNull);
  });

  group('open-session state delivery', () {
    testWidgets(
      'a waiting learner is admitted when the teacher starts without a gesture',
      (tester) async {
        final harness = _StateDeliveryWidgetHarness(
          liveState: 'scheduled',
          admitLearner: true,
        );
        await harness.pump(tester, viaPushFromHome: true);
        expect(harness.joinController.state.isJoined, isFalse);

        harness.setCanonicalLiveState('live');
        await _advanceDelivery(tester);
        await tester.pumpAndSettle();
        expect(harness.joinController.state.isJoined, isTrue);
        expect(
          find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
          findsOneWidget,
        );
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'a visible unfocused classroom still detects the teacher starting',
      (tester) async {
        final harness = _StateDeliveryWidgetHarness(liveState: 'scheduled');
        await harness.pump(tester, viaPushFromHome: true);
        addTearDown(() => _moveAppToForeground(tester));
        tester.binding.handleAppLifecycleStateChanged(
          AppLifecycleState.inactive,
        );
        await tester.pump();

        harness.setCanonicalLiveState('live');
        await _advanceDelivery(tester);
        expect(harness.controller.isEligible, isTrue);
        expect(find.text('Live pågår'), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'a recreated detector resumes with the existing classroom projection',
      (tester) async {
        final harness = _StateDeliveryWidgetHarness(liveState: 'scheduled');
        await harness.pump(tester, viaPushFromHome: true);
        final original = harness.controller;
        harness._container.invalidate(
          classroomStateDeliveryControllerProvider('classroom-1'),
        );
        await _flushDelivery(tester);
        expect(identical(harness.controller, original), isFalse);

        harness.setCanonicalLiveState('live');
        await _advanceDelivery(tester);
        expect(harness.controller.isEligible, isTrue);
        expect(find.text('Live pågår'), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'a successful unchanged entry reread restores polling after one 401',
      (tester) async {
        final harness = _StateDeliveryWidgetHarness(
          liveState: 'scheduled',
          admitLearner: true,
        );
        await harness.pump(tester, viaPushFromHome: true);
        final entryReads = harness.entryViewReads;
        harness.repository.liveStateError =
            const ClassroomStateDeliveryAccessDenied(statusCode: 401);
        await harness.controller.checkNow();
        await _flushDelivery(tester);
        expect(harness.entryViewReads, greaterThan(entryReads));
        expect(find.text('Klassrummet kunde inte laddas.'), findsNothing);

        harness.repository.liveStateError = null;
        harness.setCanonicalLiveState('live');
        await _advanceDelivery(tester);
        await tester.pumpAndSettle();
        expect(harness.joinController.state.isJoined, isTrue);
        expect(
          find.byKey(const ValueKey<String>('classroom-shared-live-workspace')),
          findsOneWidget,
        );
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'a learner who arrived from Home is told the lesson started',
      (tester) async {
        final harness = _StateDeliveryWidgetHarness(liveState: 'scheduled');
        await harness.pump(tester, viaPushFromHome: true);

        expect(find.text('Live pågår'), findsNothing);
        final readsBeforeGoLive = harness.entryViewReads;

        harness.setCanonicalLiveState('live');
        await _advanceDelivery(tester);

        expect(find.text('Live pågår'), findsOneWidget);
        expect(harness.entryViewReads, greaterThan(readsBeforeGoLive));
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'open learner view follows teacher start and end without refresh',
      (tester) async {
        final harness = _StateDeliveryWidgetHarness(liveState: 'scheduled');
        await harness.pump(tester);

        final initialReads = harness.entryViewReads;
        expect(find.text('Live pågår'), findsNothing);

        harness.setCanonicalLiveState('live');
        await _advanceDelivery(tester);
        expect(find.text('Live pågår'), findsOneWidget);
        expect(harness.entryViewReads, initialReads + 1);

        final readsAfterStart = harness.entryViewReads;
        await _advanceDelivery(tester);
        await _advanceDelivery(tester);
        expect(harness.entryViewReads, readsAfterStart);

        harness.setCanonicalLiveState('ended');
        await _advanceDelivery(tester);
        expect(find.text('Live pågår'), findsNothing);
        expect(harness.entryViewReads, readsAfterStart + 1);
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets('background and network recovery reconcile immediately', (
      tester,
    ) async {
      final harness = _StateDeliveryWidgetHarness(liveState: 'scheduled');
      await harness.pump(tester);
      addTearDown(() => _moveAppToForeground(tester));

      _moveAppToBackground(tester);
      await tester.pump();
      final pausedReads = harness.entryViewReads;
      harness.setCanonicalLiveState('live');
      await tester.pump(const Duration(milliseconds: 100));
      expect(harness.entryViewReads, pausedReads);
      expect(find.text('Live pågår'), findsNothing);

      _moveAppToForeground(tester);
      await _flushDelivery(tester);
      expect(find.text('Live pågår'), findsOneWidget);

      harness.network.setEligible(false);
      await _flushDelivery(tester);
      final offlineReads = harness.entryViewReads;
      harness.setCanonicalLiveState('ended');
      await tester.pump(const Duration(milliseconds: 100));
      expect(harness.entryViewReads, offlineReads);
      expect(find.text('Live pågår'), findsOneWidget);

      harness.network.setEligible(true);
      await _flushDelivery(tester);
      expect(find.text('Live pågår'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('auth recovery and reconnect cause safe GET reconciliation', (
      tester,
    ) async {
      final harness = _StateDeliveryWidgetHarness(
        liveState: 'scheduled',
        authenticated: false,
      );
      await harness.pump(tester);
      final unauthenticatedReads = harness.entryViewReads;

      harness.setCanonicalLiveState('live');
      await tester.pump(const Duration(milliseconds: 100));
      expect(harness.entryViewReads, unauthenticatedReads);

      harness.setAuthenticated(true, recovered: true);
      await _flushDelivery(tester);
      expect(find.text('Live pågår'), findsOneWidget);

      harness.setCanonicalLiveState('ended');
      await harness.controller.reconcileAfterTransportReconnect();
      await _flushDelivery(tester);
      expect(find.text('Live pågår'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('access denial fails closed and resumes after auth recovery', (
      tester,
    ) async {
      final harness = _StateDeliveryWidgetHarness(liveState: 'scheduled');
      await harness.pump(tester);

      harness
        ..denyEntryView = true
        ..repository.liveStateError = const ClassroomStateDeliveryAccessDenied(
          statusCode: 403,
        );
      await harness.controller.checkNow();
      await _flushDelivery(tester);
      expect(find.text('Klassrummet kunde inte laddas.'), findsOneWidget);
      final deniedFetches = harness.repository.liveStateFetchCalls;

      await tester.pump(const Duration(milliseconds: 100));
      expect(harness.repository.liveStateFetchCalls, deniedFetches);

      harness
        ..denyEntryView = false
        ..repository.liveStateError = null;
      harness.setAuthenticated(false);
      harness.setAuthenticated(true, recovered: true);
      await _flushDelivery(tester);
      expect(find.text('Klassrummet kunde inte laddas.'), findsNothing);
      expect(tester.takeException(), isNull);
    });
  });


  group('the live conversation slot', () {
    testWidgets('renders the live register beside the video under the flag', (
      tester,
    ) async {
      final harness = _RegisterSocketHarness();
      addTearDown(harness.dispose);

      await _pumpClassroomPage(
        tester,
        _entryView(),
        size: const Size(1440, 1200),
        joinLive: true,
        extraOverrides: harness.overrides(enabled: true),
      );

      expect(
        find.byKey(const ValueKey<String>('live-conversation-register')),
        findsOneWidget,
      );
      expect(find.text('Samtal i rummet'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('classroom-conversation')),
        findsNothing,
      );

      await harness.deliver(tester, sequence: 1, body: 'Hörs jag?');
      expect(find.text('Hörs jag?'), findsOneWidget);
      expect(find.text('Rut Elev'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('leaves the shipped live rendering untouched without it', (
      tester,
    ) async {
      final harness = _RegisterSocketHarness();
      addTearDown(harness.dispose);

      await _pumpClassroomPage(
        tester,
        _entryView(),
        size: const Size(1440, 1200),
        joinLive: true,
        extraOverrides: harness.overrides(enabled: false),
      );

      expect(
        find.byKey(const ValueKey<String>('live-conversation-register')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-conversation')),
        findsOneWidget,
      );
      expect(find.text('Samtal i rummet'), findsOneWidget);
      expect(harness.connectCalls, 0);
      expect(tester.takeException(), isNull);
    });

    testWidgets('leaves the resting surface alone with the flag on', (
      tester,
    ) async {
      final harness = _RegisterSocketHarness();
      addTearDown(harness.dispose);

      await _pumpClassroomPage(
        tester,
        _entryView(liveState: 'scheduled'),
        size: const Size(1440, 1200),
        extraOverrides: harness.overrides(enabled: true),
      );

      expect(
        find.byKey(const ValueKey<String>('live-conversation-register')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('classroom-conversation')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('conversation-composer')),
        findsOneWidget,
      );
      expect(harness.connectCalls, 0);
      expect(tester.takeException(), isNull);
    });


    testWidgets('the composer is offered where the projection permits it', (
      tester,
    ) async {
      final harness = _RegisterSocketHarness();
      addTearDown(harness.dispose);

      await _pumpClassroomPage(
        tester,
        _entryView(
          liveConversationAuthoring: const ClassroomLiveConversationAuthoring(
            state: 'available',
            reasonCode: 'authoring_available',
            authoritySource: 'classroom_access_authority',
          ),
        ),
        size: const Size(1440, 1200),
        joinLive: true,
        extraOverrides: harness.overrides(enabled: true),
      );

      expect(
        find.byKey(const ValueKey<String>('live-conversation-composer')),
        findsOneWidget,
      );
      expect(
        find.byKey(
          const ValueKey<String>('live-conversation-read-only-notice'),
        ),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('a denied subject reads the register and is told why', (
      tester,
    ) async {
      final harness = _RegisterSocketHarness();
      addTearDown(harness.dispose);

      await _pumpClassroomPage(
        tester,
        _entryView(
          liveConversationAuthoring: const ClassroomLiveConversationAuthoring(
            state: 'read_only',
            reasonCode: 'deny_beta_classroom_mutation',
            authoritySource: 'capability_route_registry',
            message:
                'Du följer lektionen live. Just nu kan du läsa samtalet '
                'men inte skriva.',
          ),
        ),
        size: const Size(1440, 1200),
        joinLive: true,
        extraOverrides: harness.overrides(enabled: true),
      );

      await harness.deliver(tester, sequence: 1, body: 'Läraren talar.');

      expect(
        find.byKey(const ValueKey<String>('live-conversation-register')),
        findsOneWidget,
      );
      expect(find.text('Läraren talar.'), findsOneWidget);
      expect(
        find.text(
          'Du följer lektionen live. Just nu kan du läsa samtalet '
          'men inte skriva.',
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('live-conversation-composer')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('live-conversation-composer-send')),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    });
  });

  testWidgets(
    'the learner takes the teacher video full-screen and returns to '
    'the same room, in the same place',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(liveState: 'live'),
        size: const Size(1180, 1500),
        joinLive: true,
      );

      final stage = find.byKey(
        const ValueKey<String>('classroom-shared-teacher-video'),
      );
      expect(stage, findsOneWidget);
      final affordance = find.byKey(learnerVideoExpandAffordanceKey);
      expect(
        find.descendant(of: stage, matching: affordance),
        findsOneWidget,
        reason: 'the expand affordance sits on the live video surface',
      );
      expect(
        find.descendant(
          of: stage,
          matching: find.text('Väntar på lärarens bild'),
        ),
        findsOneWidget,
      );

      final shell = find.byKey(const ValueKey<String>('classroom-shell'));
      await tester.drag(shell, const Offset(0, -220));
      await tester.pump();
      await tester.ensureVisible(affordance);
      await tester.pump();
      final scrollable = tester.state<ScrollableState>(
        find.descendant(of: shell, matching: find.byType(Scrollable)).first,
      );
      final offsetBefore = scrollable.position.pixels;

      await tester.tap(affordance);
      await tester.pump();

      final lens = find.byKey(learnerVideoFullScreenLensKey);
      expect(lens, findsOneWidget);
      expect(
        find.descendant(
          of: lens,
          matching: find.text('Väntar på lärarens bild'),
        ),
        findsOneWidget,
      );
      expect(find.text('Väntar på lärarens bild'), findsOneWidget);

      await tester.tap(find.byKey(learnerVideoFullScreenCollapseKey));
      await tester.pump();

      expect(lens, findsNothing);
      expect(
        find.descendant(
          of: stage,
          matching: find.text('Väntar på lärarens bild'),
        ),
        findsOneWidget,
      );
      expect(
        scrollable.position.pixels,
        offsetBefore,
        reason: 'return is to the same room at the same place',
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'the lens works on a phone-sized surface with large text, and the '
    '1.25 accommodation stands on return',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(liveState: 'live'),
        size: const Size(390, 900),
        textScaler: const TextScaler.linear(2),
        joinLive: true,
      );

      final stage = find.byKey(
        const ValueKey<String>('classroom-shared-teacher-video'),
      );
      expect(stage, findsOneWidget);
      final slotSize = tester.getSize(stage);
      expect(
        slotSize.width / slotSize.height,
        closeTo(1.25, 0.001),
        reason: 'large text keeps the 1.25 accommodation in the room',
      );

      final affordance = find.byKey(learnerVideoExpandAffordanceKey);
      await tester.ensureVisible(affordance);
      await tester.pump();
      await tester.tap(affordance);
      await tester.pump();

      final lens = find.byKey(learnerVideoFullScreenLensKey);
      expect(lens, findsOneWidget);
      expect(tester.getSize(lens), const Size(390, 900));
      expect(
        find.descendant(
          of: lens,
          matching: find.text('Väntar på lärarens bild'),
        ),
        findsOneWidget,
      );

      await tester.tap(find.byKey(learnerVideoFullScreenCollapseKey));
      await tester.pump();
      expect(lens, findsNothing);
      final slotAfter = tester.getSize(stage);
      expect(slotAfter.width / slotAfter.height, closeTo(1.25, 0.001));
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'the ordinary back gesture leaves the lens, never the room',
    (tester) async {
      await _pumpClassroomPage(
        tester,
        _entryView(liveState: 'live'),
        size: const Size(1180, 1500),
        joinLive: true,
      );

      final affordance = find.byKey(learnerVideoExpandAffordanceKey);
      await tester.ensureVisible(affordance);
      await tester.pump();
      await tester.tap(affordance);
      await tester.pump();
      expect(find.byKey(learnerVideoFullScreenLensKey), findsOneWidget);

      final navigator = tester.state<NavigatorState>(
        find.byType(Navigator).first,
      );
      await navigator.maybePop();
      await tester.pump();

      expect(find.byKey(learnerVideoFullScreenLensKey), findsNothing);
      expect(
        find.byKey(const ValueKey<String>('classroom-shell')),
        findsOneWidget,
        reason: 'the room route never pops',
      );
      expect(
        find.byKey(
          const ValueKey<String>('classroom-shared-live-workspace'),
        ),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    },
  );
}

final class _RegisterSocketHarness {
  final List<_RegisterFakeLink> links = <_RegisterFakeLink>[];
  LiveConversationSocketController? _controller;

  int get connectCalls => links.length;

  List<Override> overrides({required bool enabled}) {
    return <Override>[
      liveConversationRegisterFeatureFlagProvider.overrideWithValue(enabled),
      liveConversationSocketControllerProvider.overrideWith((ref, classroomId) {
        final controller = LiveConversationSocketController(
          classroomId: classroomId,
          boundary: _RegisterFakeBoundary(links),
          resolveEndpoint: (afterMessageSequence) => liveConversationSocketEndpoint(
            apiBaseUrl: Uri.parse('https://api.example.test'),
            classroomId: classroomId,
          ),
          readCredential: () async => 'access-token',
        );
        _controller = controller;
        return controller;
      }),
    ];
  }

  Future<void> deliver(
    WidgetTester tester, {
    required int sequence,
    required String body,
  }) async {
    links.single.deliver(
      jsonEncode(<String, Object?>{
        'type': liveConversationDeliveryFrameType,
        'gathering_id': 'gathering-1',
        'message': <String, Object?>{
          'message_id': 'message-$sequence',
          'message_sequence': sequence,
          'author_subject_id': 'learner-1',
          'author_state': 'active',
          'author_display': <String, Object?>{
            'display_name': 'Rut Elev',
            'avatar_url': null,
          },
          'visibility_state': 'accepted',
          'message_body': body,
          'created_at': '2026-08-04T12:00:00+00:00',
          'updated_at': '2026-08-04T12:00:00+00:00',
        },
      }),
    );
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump();
  }

  void dispose() {
    unawaited(_controller?.disposeSocket());
  }
}

final class _RegisterFakeBoundary implements LiveConversationSocketBoundary {
  _RegisterFakeBoundary(this.links);

  final List<_RegisterFakeLink> links;

  @override
  Future<LiveConversationSocketLink> connect({
    required Uri endpoint,
    required String authorization,
  }) async {
    final link = _RegisterFakeLink();
    links.add(link);
    return link;
  }
}

final class _RegisterFakeLink implements LiveConversationSocketLink {
  final StreamController<Object?> _inbound = StreamController<Object?>();

  @override
  Stream<Object?> get inbound => _inbound.stream;

  @override
  int? get closeCode => null;

  @override
  void send(String frame) {}

  @override
  Future<void> close() async {
    if (!_inbound.isClosed) await _inbound.close();
  }

  void deliver(Object? frame) => _inbound.add(frame);
}

final _stateDeliveryTestAuthProvider =
    StateProvider<ClassroomStateDeliveryAuthSignal>((ref) {
      return const ClassroomStateDeliveryAuthSignal(
        eligible: true,
        sessionGeneration: 1,
        recoveryStatus: AuthRecoveryStatus.authenticated,
      );
    });

class _StateDeliveryWidgetHarness {
  _StateDeliveryWidgetHarness({
    required String liveState,
    bool authenticated = true,
    this.admitLearner = false,
  }) : _liveState = liveState,
       initialAuthenticated = authenticated,
       repository = _RecordingClassroomEntryViewRepository(
         liveProjection: _liveProjection(liveState),
       );

  final bool initialAuthenticated;
  final bool admitLearner;
  late LiveClassroomJoinController joinController;
  final _RecordingClassroomEntryViewRepository repository;
  final _ClassroomTestNetworkMonitor network = _ClassroomTestNetworkMonitor();
  late ProviderContainer _container;
  String _liveState;
  int entryViewReads = 0;
  bool denyEntryView = false;
  int _sessionGeneration = 1;

  ClassroomStateDeliveryController get controller => _container.read(
    classroomStateDeliveryControllerProvider('classroom-1').notifier,
  );

  Future<void> pump(
    WidgetTester tester, {
    bool viaPushFromHome = false,
  }) async {
    _moveAppToForeground(tester);
    tester.view.physicalSize = const Size(390, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(network.dispose);
    joinController = _buildJoinTestController(
      tester,
      transportGrants: admitLearner,
    );

    final router = !viaPushFromHome
        ? null
        : GoRouter(
            initialLocation: RoutePath.home,
            routes: [
              GoRoute(
                path: RoutePath.home,
                name: AppRoute.home,
                builder: (context, _) => const SizedBox.shrink(),
              ),
              GoRoute(
                path: RoutePath.classroom,
                name: AppRoute.classroom,
                builder: (context, state) => ClassroomPage(
                  classroomId: state.pathParameters['classroomId']!,
                ),
              ),
            ],
          );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'http://localhost:8080',
              subscriptionsEnabled: true,
            ),
          ),
          tokenStorageProvider.overrideWithValue(
            const _ClassroomTestTokenStorage(),
          ),
          brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
          uiBackgroundRenderInputProvider.overrideWith(
            (ref, key) => _pendingBackground,
          ),
          classroomEntryViewRepositoryProvider.overrideWithValue(repository),
          classroomEntryViewProvider.overrideWith((ref, classroomId) async {
            entryViewReads += 1;
            if (denyEntryView) {
              throw const ClassroomStateDeliveryAccessDenied(statusCode: 403);
            }
            return _entryView(
              liveState: _liveState,
              liveGatheringId: 'gathering-1',
            );
          }),
          classroomConversationProvider.overrideWith((ref, classroomId) async {
            return _conversationProjection();
          }),
          classroomStateDeliveryAuthSignalProvider.overrideWith((ref) {
            return ref.watch(_stateDeliveryTestAuthProvider);
          }),
          classroomStateDeliveryNetworkMonitorProvider.overrideWithValue(
            network,
          ),
          classroomStateDeliveryJitterProvider.overrideWithValue(
            (_) => Duration.zero,
          ),
          classroomStateDeliveryPolicyProvider.overrideWithValue(
            ClassroomStateDeliveryPolicy(
              pollInterval: const Duration(milliseconds: 20),
              retryBaseDelay: const Duration(milliseconds: 5),
              maxRetryDelay: const Duration(milliseconds: 20),
              freshnessTimeout: const Duration(milliseconds: 60),
            ),
          ),
          liveClassroomLearnerJoinControllerProvider((
            classroomId: 'classroom-1',
            gatheringId: 'gathering-1',
          )).overrideWith((ref) => joinController),
          liveClassroomJoinFunnelSinkProvider.overrideWithValue(
            const InertLiveClassroomJoinFunnelSink(),
          ),
          _stateDeliveryTestAuthProvider.overrideWith(
            (ref) => ClassroomStateDeliveryAuthSignal(
              eligible: initialAuthenticated,
              sessionGeneration: _sessionGeneration,
              recoveryStatus: initialAuthenticated
                  ? AuthRecoveryStatus.authenticated
                  : AuthRecoveryStatus.reauthenticationRequired,
            ),
          ),
        ],
        child: router == null
            ? const MaterialApp(home: ClassroomPage(classroomId: 'classroom-1'))
            : MaterialApp.router(routerConfig: router),
      ),
    );
    if (router != null) {
      router.pushNamed(
        AppRoute.classroom,
        pathParameters: {'classroomId': 'classroom-1'},
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 1));
    }
    await _flushDelivery(tester);
    _container = ProviderScope.containerOf(
      tester.element(find.byType(ClassroomPage)),
    );
  }

  void setCanonicalLiveState(String value) {
    _liveState = value;
    repository.liveProjection = _liveProjection(value);
  }

  void setAuthenticated(bool value, {bool recovered = false}) {
    if (recovered) _sessionGeneration += 1;
    _container
        .read(_stateDeliveryTestAuthProvider.notifier)
        .state = ClassroomStateDeliveryAuthSignal(
      eligible: value,
      sessionGeneration: _sessionGeneration,
      recoveryStatus: value
          ? (recovered
                ? AuthRecoveryStatus.authenticated
                : AuthRecoveryStatus.idle)
          : AuthRecoveryStatus.reauthenticationRequired,
    );
  }
}

ClassroomLiveStateProjection _liveProjection(String state) {
  return ClassroomLiveStateProjection(
    state: state,
    visibility: 'visible',
    reasonCode: switch (state) {
      'live' => 'live_active',
      'ended' => 'live_ended',
      _ => 'live_scheduled',
    },
    gatheringId: 'gathering-1',
    startsAt: null,
    endsAt: null,
    allowedActions: const <String>[],
  );
}

class _ClassroomTestNetworkMonitor
    implements ClassroomStateDeliveryNetworkMonitor {
  final StreamController<bool> _controller = StreamController<bool>.broadcast();
  bool _eligible = true;

  @override
  Stream<bool> get eligibilityChanges => _controller.stream;

  @override
  Future<bool> readEligibility() async => _eligible;

  void setEligible(bool value) {
    _eligible = value;
    _controller.add(value);
  }

  void dispose() => _controller.close();
}

const Duration _deliveryCadenceFloor = Duration(seconds: 1);

Future<void> _advanceDelivery(WidgetTester tester) async {
  await tester.pump(_deliveryCadenceFloor + const Duration(milliseconds: 21));
  await _flushDelivery(tester);
}

Future<void> _flushDelivery(WidgetTester tester) async {
  for (var index = 0; index < 5; index += 1) {
    await tester.pump(const Duration(milliseconds: 1));
  }
}

void _moveAppToBackground(WidgetTester tester) {
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
}

void _moveAppToForeground(WidgetTester tester) {
  final state = tester.binding.lifecycleState;
  if (state == AppLifecycleState.resumed) return;
  if (state == AppLifecycleState.paused) {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
  }
  if (tester.binding.lifecycleState == AppLifecycleState.hidden) {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
  }
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
}

Future<void> _pumpClassroomPage(
  WidgetTester tester,
  ClassroomEntryViewPayload payload, {
  required Size size,
  ClassroomEntryViewRepository? repositoryOverride,
  AuthenticatedDownloadService? downloadServiceOverride,
  TextScaler? textScaler,
  bool joinLive = false,
  LiveClassroomJoinFunnelSink funnelSink =
      const InertLiveClassroomJoinFunnelSink(),
  List<Override> extraOverrides = const <Override>[],
}) async {
  await _pumpClassroomPageFuture(
    tester,
    (ref, classroomId) async => payload,
    size: size,
    repositoryOverride: repositoryOverride,
    downloadServiceOverride: downloadServiceOverride,
    textScaler: textScaler,
    funnelSink: funnelSink,
    joinGatheringId: payload.joinPresence?.gatheringId ?? 'gathering-1',
    transportGrants: joinLive,
    extraOverrides: extraOverrides,
  );
  if (joinLive && payload.canJoinLive) {
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));
    await tester.pumpAndSettle();
    final scrollView = find.byKey(const ValueKey<String>('classroom-shell'));
    if (scrollView.evaluate().isNotEmpty) {
      await tester.drag(scrollView.first, const Offset(0, 10000));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));
    }
  }
}

Future<void> _pumpClassroomPageRouter(
  WidgetTester tester,
  ClassroomEntryViewPayload payload, {
  required Size size,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final joinController = _buildJoinTestController(tester);

  final router = GoRouter(
    initialLocation: '/',
    routes: [
      GoRoute(
        path: '/',
        builder: (context, state) =>
            const ClassroomPage(classroomId: 'classroom-1'),
      ),
      GoRoute(
        path: RoutePath.course,
        name: AppRoute.course,
        builder: (context, state) {
          final slug = state.pathParameters['slug']!;
          return Text(
            'Course route $slug',
            key: ValueKey<String>('course-route-$slug'),
          );
        },
      ),
    ],
  );

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://localhost:8080',
            subscriptionsEnabled: true,
          ),
        ),
        tokenStorageProvider.overrideWithValue(
          const _ClassroomTestTokenStorage(),
        ),
        brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
        uiBackgroundRenderInputProvider.overrideWith(
          (ref, key) => _pendingBackground,
        ),
        classroomEntryViewProvider.overrideWith(
          (ref, classroomId) async => payload,
        ),
        classroomConversationProvider.overrideWith((ref, classroomId) async {
          return _conversationProjection();
        }),
        classroomStateDeliveryControllerProvider.overrideWith(
          (ref, classroomId) => _inertStateDeliveryController(classroomId),
        ),
        liveClassroomLearnerJoinControllerProvider((
          classroomId: 'classroom-1',
          gatheringId: 'gathering-1',
        )).overrideWith((ref) => joinController),
        liveClassroomJoinFunnelSinkProvider.overrideWithValue(
          const InertLiveClassroomJoinFunnelSink(),
        ),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 1));
}

typedef _ClassroomDeepLinkHarness = ({
  GoRouter router,
  LiveClassroomJoinController join,
});

Future<_ClassroomDeepLinkHarness> _pumpClassroomDeepLink(
  WidgetTester tester, {
  required String initialLocation,
  String? pageClassroomId,
  Size size = const Size(390, 900),
  LiveClassroomJoinFunnelSink funnelSink =
      const InertLiveClassroomJoinFunnelSink(),
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final joinController = _buildJoinTestController(tester);

  final router = GoRouter(
    initialLocation: initialLocation,
    routes: [
      GoRoute(
        path: RoutePath.login,
        builder: (context, state) => const Scaffold(
          body: Text('Logga in', key: ValueKey<String>('login-route')),
        ),
      ),
      GoRoute(
        path: RoutePath.classroom,
        name: AppRoute.classroom,
        builder: (context, state) => ClassroomPage(
          classroomId:
              pageClassroomId ?? state.pathParameters['classroomId']!,
        ),
      ),
    ],
  );

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://localhost:8080',
            subscriptionsEnabled: true,
          ),
        ),
        tokenStorageProvider.overrideWithValue(
          const _ClassroomTestTokenStorage(),
        ),
        brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
        uiBackgroundRenderInputProvider.overrideWith(
          (ref, key) => _pendingBackground,
        ),
        classroomEntryViewProvider.overrideWith(
          (ref, classroomId) async => _entryView(),
        ),
        classroomConversationProvider.overrideWith((ref, classroomId) async {
          return _conversationProjection();
        }),
        classroomStateDeliveryControllerProvider.overrideWith(
          (ref, classroomId) => _inertStateDeliveryController(classroomId),
        ),
        liveClassroomLearnerJoinControllerProvider((
          classroomId: 'classroom-1',
          gatheringId: 'gathering-1',
        )).overrideWith((ref) => joinController),
        liveClassroomJoinFunnelSinkProvider.overrideWithValue(funnelSink),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 1));
  await tester.pumpAndSettle();
  return (router: router, join: joinController);
}

Future<void> _pumpClassroomPageFuture(
  WidgetTester tester,
  Future<ClassroomEntryViewPayload> Function(Ref ref, String classroomId)
  builder, {
  required Size size,
  ClassroomEntryViewRepository? repositoryOverride,
  AuthenticatedDownloadService? downloadServiceOverride,
  TextScaler? textScaler,
  String joinGatheringId = 'gathering-1',
  bool transportGrants = true,
  LiveClassroomJoinFunnelSink funnelSink =
      const InertLiveClassroomJoinFunnelSink(),
  List<Override> extraOverrides = const <Override>[],
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final joinTransport = LiveClassroomTransportController(
    classroomId: 'classroom-1',
    authoritySource: _JoinTestAuthoritySource(grants: transportGrants),
    roomBoundary: _JoinTestRoomBoundary(),
    enabled: true,
    timerFactory: (duration, callback) => _JoinTestTimer(),
  );
  addTearDown(joinTransport.disposeTransport);
  final joinController = LiveClassroomJoinController(
    gatheringId: joinGatheringId,
    runtimeController: _JoinTestRuntimeController(joinTransport),
    transportController: joinTransport,
    funnelSink: funnelSink,
    audience: 'learner',
  );

  await tester.pumpWidget(
    ProviderScope(
      key: UniqueKey(),
      overrides: [
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://localhost:8080',
            subscriptionsEnabled: true,
          ),
        ),
        tokenStorageProvider.overrideWithValue(
          const _ClassroomTestTokenStorage(),
        ),
        brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
        uiBackgroundRenderInputProvider.overrideWith(
          (ref, key) => _pendingBackground,
        ),
        if (repositoryOverride != null)
          classroomEntryViewRepositoryProvider.overrideWithValue(
            repositoryOverride,
          ),
        if (downloadServiceOverride != null)
          authenticatedDownloadServiceProvider.overrideWithValue(
            downloadServiceOverride,
          ),
        classroomEntryViewProvider.overrideWith(builder),
        classroomConversationProvider.overrideWith((ref, classroomId) async {
          final repository = repositoryOverride;
          if (repository != null) {
            return repository.fetchConversation(classroomId);
          }
          return _conversationProjection();
        }),
        classroomStateDeliveryControllerProvider.overrideWith(
          (ref, classroomId) => _inertStateDeliveryController(classroomId),
        ),
        liveClassroomLearnerJoinControllerProvider((
          classroomId: 'classroom-1',
          gatheringId: joinGatheringId,
        )).overrideWith((ref) => joinController),
        liveClassroomJoinFunnelSinkProvider.overrideWithValue(funnelSink),
        ...extraOverrides,
      ],
      child: MaterialApp(
        builder: textScaler == null
            ? null
            : (context, child) {
                return MediaQuery(
                  data: MediaQuery.of(context).copyWith(textScaler: textScaler),
                  child: child!,
                );
              },
        home: const ClassroomPage(classroomId: 'classroom-1'),
      ),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 1));
}

ClassroomEntryViewPayload _entryView({
  String liveState = 'live',
  String? liveReasonCode,
  String? liveGatheringId,
  String courseFamilyName = 'Meditation',
  List<ClassroomAuthorizedCourse>? authorizedCourses,
  ClassroomNextGathering? nextGathering,
  ClassroomTeacherBoard? teacherBoard,
  ClassroomCourseMaterial? courseMaterial,
  ClassroomTimelyArea? timelyArea,
  ClassroomWaitingRoom? waitingRoom,
  ClassroomRecording? recording,
  ClassroomReplay? replay,
  ClassroomLiveConversationAuthoring? liveConversationAuthoring,
  ClassroomLiveConversationModeration? liveConversationModeration,
  ClassroomLessonEndState? lessonEndState,
  ClassroomLiveWaitingState? liveWaitingState,
  ClassroomLivePreliveWindow? livePreliveWindow,
  ClassroomGatheringCountdown? gatheringCountdown,
  bool joinOpportunityBeforeLive = false,

  bool disableJoinCta = false,

  bool omitJoinPresence = false,
}) {
  final canonicalGatheringId = liveState == 'live' || joinOpportunityBeforeLive
      ? (liveGatheringId ?? 'gathering-1')
      : null;
  return ClassroomEntryViewPayload(
    classroomId: 'classroom-1',
    courseGroupId: 'course-family-1',
    classroomIdentity: ClassroomIdentity(courseFamilyName: courseFamilyName),
    authorizedCourses:
        authorizedCourses ??
        [
          _authorizedCourse(
            courseId: 'course-1',
            slug: 'course-one',
            title: 'Course One',
            groupPosition: 1,
            progressionLabel: 'Introduktion',
            lessonTitle: 'Lesson One',
            lessonLabel: 'Introduktion',
            coverUrl: 'https://cdn.test/course-one.jpg',
            coverAlt: 'Course One cover',
          ),
          _authorizedCourse(
            courseId: 'course-2',
            slug: 'course-two',
            title: 'Course Two',
            groupPosition: 2,
            progressionLabel: 'Steg 1',
            lessonTitle: 'Lesson Two',
            lessonLabel: 'Steg 1',
            coverUrl: null,
            coverAlt: null,
          ),
        ],
    teacherBoard:
        teacherBoard ??
        const ClassroomTeacherBoard(
          state: 'published',
          visibility: 'visible',
          reasonCode: 'teacher_board_published',
          message: 'Välkommen till rummet.',
          effectiveVersion: 2,
          publishedAt: '2026-07-02T10:00:00Z',
          teacher: _teacherBoardTeacher,
        ),
    nextGathering:
        nextGathering ??
        _gathering(
          state: 'scheduled',
          startsAt: '2026-07-02T10:00:00Z',
          endsAt: '2026-07-02T11:00:00Z',
        ),
    conversation: const ClassroomConversationSummary(
      state: 'active',
      unreadCount: 3,
      pinnedCount: 1,
    ),
    liveConversationAuthoring:
        liveConversationAuthoring ??
        const ClassroomLiveConversationAuthoring(
          state: 'available',
          reasonCode: 'authoring_available',
          authoritySource: 'classroom_access_authority',
        ),
    liveConversationModeration:
        liveConversationModeration ??
        const ClassroomLiveConversationModeration(
          state: 'unavailable',
          reasonCode: 'subject_does_not_own_parent_gathering',
          authoritySource: 'gathering_teacher_ownership',
        ),
    courseMaterial: courseMaterial ?? _courseMaterial(),
    liveState: ClassroomLiveState(
      state: liveState,
      reasonCode: liveReasonCode,
      gatheringId: canonicalGatheringId,
    ),
    lessonEndState:
        lessonEndState ??
        (liveState == 'ended'
            ? _lessonEndState()
            : ClassroomLessonEndState.inactive),
    liveWaitingState:
        liveWaitingState ??
        (liveState == 'live'
            ? _liveWaitingState()
            : ClassroomLiveWaitingState.inactive),
    livePreliveWindow:
        livePreliveWindow ??
        (const {'scheduled', 'preparing', 'opening'}.contains(liveState)
            ? _livePreliveWindow()
            : ClassroomLivePreliveWindow.inactive),
    gatheringCountdown: gatheringCountdown ?? ClassroomGatheringCountdown.none,
    timelyArea: timelyArea ?? _timelyAreaForLiveState(liveState),
    waitingRoom: waitingRoom ?? _waitingRoom(),
    recording:
        recording ??
        const ClassroomRecording(
          state: 'unavailable',
          visibility: 'visible',
          reasonCode: 'classroom.recording.unavailable',
        ),
    replay: replay ?? _replay(),
    joinPresence: canonicalGatheringId == null || omitJoinPresence
        ? null
        : ClassroomJoinPresence(
            joinPresenceId: 'join_presence:$canonicalGatheringId',
            gatheringId: canonicalGatheringId,
            styleToken: 'constellation.blue',
            semanticColor: 'blue',
          ),
    cta: canonicalGatheringId == null || disableJoinCta
        ? const ClassroomEntryCta.unavailable()
        : ClassroomEntryCta(
            type: 'join_live',
            enabled: true,
            reasonCode: 'join_available',
            gatheringId: canonicalGatheringId,
          ),
  );
}

ClassroomLiveWaitingState _liveWaitingState() {
  return ClassroomLiveWaitingState.fromJson(<String, dynamic>{
    'state': 'waiting',
    'text_bundles': <Object?>[
      <String, Object?>{
        'bundle_id': 'live_lesson_admission.learner_waiting_state.v1',
        'locale': 'sv-SE',
        'texts': <String, Object?>{
          'live_lesson_admission.learner_waiting_state.eyebrow': 'Live',
          'live_lesson_admission.learner_waiting_state.title':
              'Lektionen har börjat',
          'live_lesson_admission.learner_waiting_state.body':
              'Du tas in i klassrummet när det är klart. '
                  'Du behöver inte göra något.',
        },
      },
    ],
  });
}

ClassroomLivePreliveWindow _livePreliveWindow() {
  return ClassroomLivePreliveWindow.fromJson(<String, dynamic>{
    'state': 'waiting',
    'text_bundles': <Object?>[
      <String, Object?>{
        'bundle_id': 'live_lesson_admission.learner_prelive_window.v1',
        'locale': 'sv-SE',
        'texts': <String, Object?>{
          'live_lesson_admission.learner_prelive_window.eyebrow': 'Väntrum',
          'live_lesson_admission.learner_prelive_window.title':
              'Lektionen har inte börjat än',
          'live_lesson_admission.learner_prelive_window.body':
              'Du tas in i klassrummet när det är dags. '
                  'Du behöver inte göra något – stanna kvar här.',
        },
      },
    ],
  });
}

ClassroomGatheringCountdown _gatheringCountdown({
  required String mode,
  String? targetAt,
}) {
  return ClassroomGatheringCountdown.fromJson(<String, dynamic>{
    'mode': mode,
    'target_at': targetAt,
    'text_bundles': <Object?>[
      <String, Object?>{
        'bundle_id': 'classroom_gathering_countdown.v1',
        'locale': 'sv-SE',
        'texts': <String, Object?>{
          'classroom_gathering_countdown.label': 'Börjar om',
          'classroom_gathering_countdown.due':
              'Samlingen kan börja när som helst.',
        },
      },
    ],
  });
}

ClassroomLessonEndState _lessonEndState() {
  return ClassroomLessonEndState.fromJson(<String, dynamic>{
    'state': 'ended',
    'text_bundles': <Object?>[
      <String, Object?>{
        'bundle_id': 'live_lesson_closure.learner_end_state.v1',
        'locale': 'sv-SE',
        'version': 'catalog_v1',
        'texts': <String, Object?>{
          'live_lesson_closure.learner_end_state.eyebrow': 'Färdig',
          'live_lesson_closure.learner_end_state.title': 'Lektionen är slut',
          'live_lesson_closure.learner_end_state.body':
              'Samtalet hörde till lektionen och tas bort snart. '
              'Klassrummets samtal och kursmaterial finns kvar. '
              'Du behöver inte göra något.',
        },
      },
    ],
  });
}

ClassroomTimelyArea _timelyArea({
  String eventKind = 'live',
  String state = 'live',
  String title = 'Live pågår',
  String? subtitle,
}) {
  return ClassroomTimelyArea(
    visibility: 'visible',
    reasonCode: switch ((eventKind, state)) {
      ('live', 'opening') => 'timely_area.live_opening',
      ('live', 'ending') => 'timely_area.live_ending',
      ('next_gathering', 'scheduled') => 'timely_area.upcoming_gathering',
      _ => 'timely_area.live_active',
    },
    event: ClassroomTimelyEvent(
      eventKind: eventKind,
      state: state,
      title: title,
      subtitle: subtitle,
    ),
  );
}

ClassroomTimelyArea _timelyAreaForLiveState(String liveState) {
  return switch (liveState) {
    'opening' => _timelyArea(state: 'opening', title: 'Live öppnar snart'),
    'ending' => _timelyArea(state: 'ending', title: 'Live avslutas'),
    'live' => _timelyArea(),
    _ => _hiddenTimelyArea(),
  };
}

ClassroomTimelyArea _hiddenTimelyArea() {
  return const ClassroomTimelyArea(
    visibility: 'hidden',
    reasonCode: 'timely_area.no_current_event',
    event: null,
  );
}

ClassroomWaitingRoom _waitingRoom({
  int expectedCount = 0,
  int joinedCount = 0,
  int readyCount = 0,
  int waitingCount = 0,
  int pendingCount = 0,
}) {
  return ClassroomWaitingRoom(
    state: 'ready',
    visibility: 'visible',
    reasonCode: 'classroom.waiting_room.ready',
    label: 'Klassrummet är redo',
    summary: 'Klassrummet är redo inför undervisningen.',
    teacher: ClassroomWaitingRoomReadinessItem(
      state: 'ready',
      reasonCode: 'classroom.waiting_room.teacher.ready',
      label: 'Läraren är redo',
      detail: 'Läraråtkomsten är bekräftad av klassrummet.',
    ),
    gathering: ClassroomWaitingRoomReadinessItem(
      state: 'ready',
      reasonCode: 'classroom.waiting_room.gathering.ready',
      label: 'Samlingen är vald',
      detail: 'Nästa samling är förberedd för klassrummet.',
    ),
    live: ClassroomWaitingRoomReadinessItem(
      state: 'ready',
      reasonCode: 'classroom.waiting_room.live.ready',
      label: 'Live är redo',
      detail: 'Klassrummet tillåter nästa live-steg.',
    ),
    participants: ClassroomWaitingRoomParticipantReadiness(
      state: 'ready',
      reasonCode: 'classroom.waiting_room.participants.ready',
      label: 'Alla är redo',
      detail: 'Deltagarberedskap är klassrumsägd.',
      expectedCount: expectedCount,
      joinedCount: joinedCount,
      readyCount: readyCount,
      waitingCount: waitingCount,
      pendingCount: pendingCount,
    ),
  );
}

ClassroomReplay _replay({
  String state = 'published',
  List<ClassroomReplayItem>? items,
  int pendingCount = 0,
  String? playbackToken,
}) {
  return ClassroomReplay(
    state: state,
    visibility: {'hidden', 'archived', 'removed'}.contains(state)
        ? 'hidden'
        : 'visible',
    reasonCode: 'classroom.replay.$state',
    items: items ??
        [
          ClassroomReplayItem(
            replayId: 'replay-1',
            recordingArtifactId: 'recording-artifact-1',
            title: 'First Replay',
            description: 'A quiet return to the first gathering.',
            displayOrder: 1,
            mediaAssetId: 'media-asset-1',
            mediaType: 'video',
            playbackEndpoint: '/classrooms/classroom-1/replay/replay-1/media',
            playbackToken: playbackToken,
            publishedAt: '2026-07-02T10:00:00Z',
          ),
        ],
    pendingCount: pendingCount,
  );
}

ClassroomCourseMaterial _courseMaterial({
  String title = 'Workbook',
  String description = 'A gentle guide.',
}) {
  return ClassroomCourseMaterial(
    state: 'available',
    visibility: 'visible',
    reasonCode: 'course_material_available',
    unreadCount: 1,
    items: [
      ClassroomCourseMaterialItem(
        materialId: 'material-1',
        versionId: 'material-version-1',
        title: title,
        description: description,
        groupLabel: 'Practice',
        displayOrder: 1,
        mediaType: 'document',
        downloadEndpoint:
            '/classrooms/classroom-1/course-material/material-1/download',
        unread: true,
        effectiveVersion: 2,
        publishedAt: '2026-07-02T10:00:00Z',
      ),
    ],
  );
}

ClassroomAuthorizedCourse _authorizedCourse({
  required String courseId,
  required String slug,
  required String title,
  required int groupPosition,
  required String progressionLabel,
  required String lessonTitle,
  required String lessonLabel,
  required String? coverUrl,
  required String? coverAlt,
  String ctaLabel = 'Fortsätt',
}) {
  return ClassroomAuthorizedCourse(
    courseId: courseId,
    slug: slug,
    title: title,
    groupPosition: groupPosition,
    progressionLabel: progressionLabel,
    entry: ClassroomAuthorizedCourseEntry(
      cover: coverUrl == null
          ? null
          : ClassroomAuthorizedCourseEntryCover(url: coverUrl, alt: coverAlt),
      lessonTitle: lessonTitle,
      lessonLabel: lessonLabel,
      cta: ClassroomAuthorizedCourseEntryCta(
        type: 'open_course_entry',
        label: ctaLabel,
        enabled: true,
        reasonCode: null,
        reasonText: null,
        action: ClassroomAuthorizedCourseEntryCtaAction(
          type: 'open_course_entry',
          route: '/course/$slug',
          courseId: courseId,
          courseSlug: slug,
        ),
      ),
    ),
    accessSource: 'course_access',
  );
}

ClassroomNextGathering _gathering({
  required String state,
  String? startsAt,
  String? endsAt,
  String? title,
}) {
  return ClassroomNextGathering(
    state: state,
    title: title,
    startsAt: startsAt,
    endsAt: endsAt,
  );
}

final _pendingLogo = Completer<BrandLogoRenderInput>().future;
final _pendingBackground = Completer<UiBackgroundRenderInput>().future;

const _teacherBoardTeacher = ClassroomTeacherBoardTeacher(
  id: 'teacher-1',
  displayName: 'Aveli Teacher',
  avatar: ClassroomTeacherBoardAvatar(url: '/profiles/avatar/avatar-1'),
);

class _ClassroomTestTokenStorage extends TokenStorage {
  const _ClassroomTestTokenStorage();

  @override
  Future<String?> readAccessToken() async => null;
}

class _DownloadRequest {
  const _DownloadRequest({required this.endpoint, required this.suggestedName});

  final String endpoint;
  final String? suggestedName;

  @override
  bool operator ==(Object other) {
    return other is _DownloadRequest &&
        other.endpoint == endpoint &&
        other.suggestedName == suggestedName;
  }

  @override
  int get hashCode => Object.hash(endpoint, suggestedName);

  @override
  String toString() {
    return '_DownloadRequest(endpoint: $endpoint, suggestedName: $suggestedName)';
  }
}

class _RecordingAuthenticatedDownloadService
    implements AuthenticatedDownloadService {
  _RecordingAuthenticatedDownloadService({this.failDownloads = false});

  final bool failDownloads;
  final requests = <_DownloadRequest>[];

  @override
  Future<void> startDownload(
    String endpoint, {
    String? suggestedName,
    bool Function()? isCurrent,
  }) async {
    requests.add(
      _DownloadRequest(endpoint: endpoint, suggestedName: suggestedName),
    );
    if (failDownloads) {
      throw StateError('download unavailable');
    }
  }
}

class _JoinTestAuthoritySource
    implements LiveClassroomTransportAuthoritySource {
  const _JoinTestAuthoritySource({this.grants = true});

  final bool grants;

  @override
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String classroomId,
  ) async {
    if (!grants) {
      throw StateError('live_classroom_transport.authority_denied');
    }
    return LiveClassroomTransportCredentials(
      endpoint: 'wss://media.test',
      authorization: 'join-token',
      expiresAt: DateTime.now().toUtc().add(const Duration(hours: 1)),
      role: LiveClassroomTransportAuthorityRole.participant,
    );
  }
}

class _JoinTestRoomBoundary implements LiveClassroomTransportRoomBoundary {
  final _events = StreamController<LiveClassroomTransportRoomEvent>.broadcast();

  void emit(LiveClassroomTransportRoomEvent event) => _events.add(event);

  @override
  Stream<LiveClassroomTransportRoomEvent> get events => _events.stream;

  @override
  Future<void> connect(LiveClassroomTransportConnectRequest request) async {}

  @override
  Future<void> disconnect() async {}

  @override
  Future<void> dispose() => _events.close();
}

class _JoinTestTimer implements Timer {
  @override
  bool get isActive => false;

  @override
  int get tick => 0;

  @override
  void cancel() {}
}

class _JoinTestRuntimeController implements LiveClassroomRuntimeController {
  _JoinTestRuntimeController(this.transportController);

  final LiveClassroomTransportController transportController;

  @override
  Future<void> start() => transportController.connect();

  @override
  Future<void> stop() => transportController.disconnect();
}

final class _FunnelRow {
  _FunnelRow({
    required this.event,
    required this.classroomId,
    required this.audience,
    required this.attemptId,
    this.gatheringId,
    this.liveState,
    this.canJoinLive,
    this.failureReasonCode,
    this.httpStatusClass,
  });

  final LiveClassroomJoinFunnelEvent event;
  final String classroomId;
  final String audience;
  final String? attemptId;
  final String? gatheringId;
  final String? liveState;
  final bool? canJoinLive;
  final String? failureReasonCode;
  final String? httpStatusClass;
}

final class _RecordingJoinFunnelSink implements LiveClassroomJoinFunnelSink {
  final List<_FunnelRow> rows = [];
  int attempts = 0;
  String? _attemptId;

  List<_FunnelRow> blocked(String reason) => rows
      .where(
        (row) =>
            row.event == LiveClassroomJoinFunnelEvent.joinBlocked &&
            row.failureReasonCode == reason,
      )
      .toList();

  @override
  String beginAttempt() {
    attempts += 1;
    _attemptId = 'attempt-$attempts';
    return _attemptId!;
  }

  @override
  String? get currentAttemptId => _attemptId;

  @override
  void report({
    required LiveClassroomJoinFunnelEvent event,
    required String classroomId,
    required String audience,
    String? gatheringId,
    String? liveState,
    bool? canJoinLive,
    String? transportPhase,
    String? failureReasonCode,
    String? failureKind,
    String? failureClass,
    String? httpStatusClass,
    int? durationMs,
  }) {
    rows.add(
      _FunnelRow(
        event: event,
        classroomId: classroomId,
        audience: audience,
        attemptId: _attemptId,
        gatheringId: gatheringId,
        liveState: liveState,
        canJoinLive: canJoinLive,
        failureReasonCode: failureReasonCode,
        httpStatusClass: httpStatusClass,
      ),
    );
  }
}

final class _ExplodingJoinFunnelSink implements LiveClassroomJoinFunnelSink {
  const _ExplodingJoinFunnelSink();

  @override
  String beginAttempt() => throw StateError('sink exploded on begin');

  @override
  String? get currentAttemptId => throw StateError('sink exploded on read');

  @override
  void report({
    required LiveClassroomJoinFunnelEvent event,
    required String classroomId,
    required String audience,
    String? gatheringId,
    String? liveState,
    bool? canJoinLive,
    String? transportPhase,
    String? failureReasonCode,
    String? failureKind,
    String? failureClass,
    String? httpStatusClass,
    int? durationMs,
  }) {
    throw StateError('sink exploded on report');
  }
}

void _evaluateJoinIntentNow(WidgetTester tester) {
  // ignore: avoid_dynamic_calls
  (tester.state(find.byType(ClassroomPage)) as dynamic)
      .debugEvaluateJoinIntent();
}

final _joinAttemptLiveStateProvider = StateProvider<String>((ref) => 'live');
final _joinAttemptGatheringProvider = StateProvider<String>((ref) => 'gathering-1');

class _CountingAuthoritySource implements LiveClassroomTransportAuthoritySource {
  _CountingAuthoritySource({
    this.grants = false,
    this.gate,
    this.failureReason,
    this.delegate,
  });

  bool grants;
  final String? failureReason;
  final LiveClassroomTransportAuthoritySource? delegate;

  final Completer<void>? gate;
  int calls = 0;

  @override
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String classroomId,
  ) async {
    calls += 1;
    final pending = gate;
    if (pending != null && !pending.isCompleted) {
      await pending.future;
    }
    final source = delegate;
    if (source != null) return source.requestTransportAuthority(classroomId);
    if (!grants) {
      final reason = failureReason;
      if (reason != null) {
        throw LiveClassroomTransportAuthorityException(reason);
      }
      throw StateError('live_classroom_transport.authority_denied');
    }
    return LiveClassroomTransportCredentials(
      endpoint: 'wss://media.test',
      authorization: 'join-token',
      expiresAt: DateTime.now().toUtc().add(const Duration(hours: 1)),
      role: LiveClassroomTransportAuthorityRole.participant,
    );
  }
}

class _DeniedJoinAdapter implements HttpClientAdapter {
  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    return ResponseBody.fromString(
      jsonEncode({'detail': 'gathering_audience_not_eligible'}),
      403,
      headers: {Headers.contentTypeHeader: ['application/json']},
    );
  }
}

class _JoinAttemptHarness {
  _JoinAttemptHarness({
    required String liveState,
    bool grants = false,
    LiveClassroomJoinFunnelSink? funnelSink,
    Completer<void>? tokenGate,
    String? failureReason,
    LiveClassroomTransportAuthoritySource? authoritySource,
    this.joinDelay,
  }) : _liveState = liveState,
       _funnelSink = funnelSink,
       authority = _CountingAuthoritySource(
         grants: grants,
         gate: tokenGate,
         failureReason: failureReason,
         delegate: authoritySource,
       );

  final _CountingAuthoritySource authority;
  final LiveClassroomJoinDelay? joinDelay;
  final LiveClassroomJoinFunnelSink? _funnelSink;
  String _liveState;
  late ProviderContainer _container;
  late _JoinTestRoomBoundary _roomBoundary;
  late LiveClassroomTransportController _transport;

  Future<void> disconnect() => _transport.disconnect();

  int get tokenRequests => authority.calls;
  int entryViewReads = 0;
  int joinControllersCreated = 0;
  int runtimeStops = 0;
  Completer<void>? entryViewGate;
  Object? entryViewError;

  void emitDisplaced() {
    _roomBoundary.emit(LiveClassroomTransportRoomEvent.displaced);
  }

  Future<void> pump(
    WidgetTester tester, {
    bool withRouter = false,
    List<Override> extraOverrides = const [],
  }) async {
    _moveAppToForeground(tester);
    tester.view.physicalSize = const Size(390, 1100);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    _roomBoundary = _JoinTestRoomBoundary();
    final transport = LiveClassroomTransportController(
      classroomId: 'classroom-1',
      authoritySource: authority,
      roomBoundary: _roomBoundary,
      enabled: true,
      timerFactory: (duration, callback) => _JoinTestTimer(),
    );
    _transport = transport;
    addTearDown(transport.disposeTransport);
    final overrides = <Override>[
      appConfigProvider.overrideWithValue(
        const AppConfig(
          apiBaseUrl: 'http://localhost:8080',
          subscriptionsEnabled: true,
        ),
      ),
      tokenStorageProvider.overrideWithValue(const _ClassroomTestTokenStorage()),
      brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
      uiBackgroundRenderInputProvider.overrideWith(
        (ref, key) => _pendingBackground,
      ),
      _joinAttemptLiveStateProvider.overrideWith((ref) => _liveState),
      classroomEntryViewProvider.overrideWith((ref, classroomId) async {
        final liveState = ref.watch(_joinAttemptLiveStateProvider);
        final gatheringId = ref.watch(_joinAttemptGatheringProvider);
        entryViewReads += 1;
        final gate = entryViewGate;
        if (gate != null) await gate.future;
        if (entryViewError != null) throw entryViewError!;
        return _entryView(
          liveState: liveState,
          liveGatheringId: gatheringId,
          joinOpportunityBeforeLive: true,
        );
      }),
      classroomConversationProvider.overrideWith((ref, classroomId) async {
        return _conversationProjection();
      }),
      classroomStateDeliveryControllerProvider.overrideWith(
        (ref, classroomId) => _inertStateDeliveryController(classroomId),
      ),
      liveClassroomLearnerJoinControllerProvider.overrideWith((ref, key) {
        joinControllersCreated += 1;
        final runtime = _JoinTestRuntimeController(transport);
        ref.onDispose(() {
          runtimeStops += 1;
          unawaited(runtime.stop());
        });
        return LiveClassroomJoinController(
          gatheringId: key.gatheringId,
          runtimeController: runtime,
          transportController: transport,
          funnelSink: _funnelSink ?? const InertLiveClassroomJoinFunnelSink(),
          audience: 'learner',
          delay: joinDelay,
        );
      }),
      liveClassroomJoinFunnelSinkProvider.overrideWithValue(
        _funnelSink ?? const InertLiveClassroomJoinFunnelSink(),
      ),
      ...extraOverrides,
    ];

    await tester.pumpWidget(
      ProviderScope(
        overrides: overrides,
        child: withRouter
            ? MaterialApp.router(
                routerConfig: GoRouter(
                  initialLocation: RoutePath.classroomWithId('classroom-1'),
                  routes: [
                    GoRoute(
                      path: RoutePath.checkoutMembership,
                      builder: (_, _) => Scaffold(
                        appBar: AppBar(title: const Text('Medlemskassan')),
                      ),
                    ),
                    GoRoute(
                      path: RoutePath.classroom,
                      name: AppRoute.classroom,
                      builder: (context, state) => ClassroomPage(
                        classroomId: state.pathParameters['classroomId']!,
                      ),
                    ),
                  ],
                ),
              )
            : const MaterialApp(home: ClassroomPage(classroomId: 'classroom-1')),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));
    _container = ProviderScope.containerOf(
      tester.element(find.byType(ClassroomPage)),
    );
  }

  Future<void> poll(WidgetTester tester) async {
    _container.invalidate(classroomEntryViewProvider('classroom-1'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));
    await tester.pump(const Duration(milliseconds: 1));
  }

  Future<void> setGathering(WidgetTester tester, String value) async {
    _container.read(_joinAttemptGatheringProvider.notifier).state = value;
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));
    await tester.pump(const Duration(milliseconds: 1));
  }

  Future<void> setLiveState(WidgetTester tester, String value) async {
    _liveState = value;
    _container.read(_joinAttemptLiveStateProvider.notifier).state = value;
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));
    await tester.pump(const Duration(milliseconds: 1));
  }
}

LiveClassroomJoinController _buildJoinTestController(
  WidgetTester tester, {
  String gatheringId = 'gathering-1',
  bool transportGrants = true,
}) {
  final transport = LiveClassroomTransportController(
    classroomId: 'classroom-1',
    authoritySource: _JoinTestAuthoritySource(grants: transportGrants),
    roomBoundary: _JoinTestRoomBoundary(),
    enabled: true,
    timerFactory: (duration, callback) => _JoinTestTimer(),
  );
  addTearDown(transport.disposeTransport);
  return LiveClassroomJoinController(
    gatheringId: gatheringId,
    runtimeController: _JoinTestRuntimeController(transport),
    transportController: transport,
  );
}

class _RecordingClassroomEntryViewRepository
    implements ClassroomEntryViewRepository {
  _RecordingClassroomEntryViewRepository({
    ClassroomConversationProjection? conversation,
    this.fetchConversationFailuresRemaining = 0,
    this.liveProjection = const ClassroomLiveStateProjection(
      state: 'live',
      visibility: 'visible',
      reasonCode: 'live_active',
      gatheringId: null,
      startsAt: null,
      endsAt: null,
      allowedActions: <String>[],
    ),
  }) : conversation = conversation ?? _conversationProjection();

  final fetchedEndpoints = <String>[];
  final postedMessages = <String>[];
  int fetchConversationCalls = 0;
  int fetchConversationFailuresRemaining;
  int markReadCount = 0;
  int liveStateFetchCalls = 0;
  ClassroomConversationProjection conversation;
  ClassroomLiveStateProjection liveProjection;
  Object? liveStateError;

  @override
  Future<ClassroomLiveStateProjection> fetchLiveState(
    String classroomId,
  ) async {
    liveStateFetchCalls += 1;
    final error = liveStateError;
    if (error != null) throw error;
    return liveProjection;
  }

  @override
  Future<ClassroomEntryViewPayload> fetchEntryView(String classroomId) {
    throw UnimplementedError('entry view provider is overridden in tests');
  }

  @override
  Future<Uint8List> fetchBackendBytes(String endpoint) async {
    fetchedEndpoints.add(endpoint);
    return Uint8List(0);
  }

  int fetchReplayProjectionCalls = 0;
  ClassroomReplay? replayProjection;
  Completer<ClassroomReplay>? replayProjectionPending;

  @override
  Future<ClassroomReplay> fetchReplayProjection(String classroomId) async {
    fetchReplayProjectionCalls += 1;
    if (replayProjectionPending != null) return replayProjectionPending!.future;
    return replayProjection ?? _replay();
  }

  @override
  Uri replayPlaybackUri({required String endpoint, required String token}) {
    return replayPlaybackUriFor(
      base: Uri.parse('https://api.test$endpoint'),
      token: token,
    );
  }

  @override
  Future<ClassroomConversationProjection> fetchConversation(
    String classroomId,
  ) async {
    fetchConversationCalls += 1;
    if (fetchConversationFailuresRemaining > 0) {
      fetchConversationFailuresRemaining -= 1;
      throw StateError('provider transport storage unavailable');
    }
    return conversation;
  }

  @override
  Future<ClassroomConversationProjection> postConversationMessage(
    String classroomId, {
    required String messageBody,
  }) async {
    final normalized = messageBody.trim();
    postedMessages.add(normalized);
    final nextMessage = ClassroomConversationMessage(
      messageId: 'message-posted-${postedMessages.length}',
      threadId: 'thread-1',
      messageSequence: conversation.messages.length + 1,
      authorSubjectId: 'subject-current',
      authorState: 'active',
      lifecycleStatus: 'accepted',
      visibility: 'visible',
      messageBody: normalized,
      pinned: false,
      createdAt: '2026-07-02T10:30:00Z',
      updatedAt: '2026-07-02T10:30:00Z',
    );
    conversation = _conversationProjection(
      unreadCount: 0,
      messages: [...conversation.messages, nextMessage],
      pinnedMessages: conversation.pinnedMessages,
    );
    return conversation;
  }

  @override
  Future<ClassroomConversationProjection> markConversationRead(
    String classroomId,
  ) async {
    markReadCount += 1;
    conversation = _conversationProjection(
      unreadCount: 0,
      messages: conversation.messages,
      pinnedMessages: conversation.pinnedMessages,
    );
    return conversation;
  }
}

ClassroomStateDeliveryController _inertStateDeliveryController(
  String classroomId,
) {
  return ClassroomStateDeliveryController(
    classroomId: classroomId,
    fetchLiveState: () async => const ClassroomLiveStateProjection(
      state: 'scheduled',
      visibility: 'visible',
      reasonCode: 'scheduled',
      gatheringId: null,
      startsAt: null,
      endsAt: null,
      allowedActions: <String>[],
    ),
    reconcileEntryView: () async => '',
    policy: ClassroomStateDeliveryPolicy(
      pollInterval: const Duration(days: 1),
      retryBaseDelay: const Duration(days: 1),
      maxRetryDelay: const Duration(days: 1),
      freshnessTimeout: const Duration(days: 1),
    ),
    observer: const _NoopClassroomStateDeliveryObserver(),
  );
}

class _NoopClassroomStateDeliveryObserver
    implements ClassroomStateDeliveryObserver {
  const _NoopClassroomStateDeliveryObserver();

  @override
  void record({
    required String classroomId,
    required ClassroomStateDeliveryPhase phase,
    required int requestCount,
    required int failureCount,
    String? reasonCode,
    Object? error,
  }) {}
}

ClassroomConversationProjection _conversationProjection({
  int unreadCount = 2,
  List<ClassroomConversationMessage> messages = const [
    ClassroomConversationMessage(
      messageId: 'message-1',
      threadId: 'thread-1',
      messageSequence: 1,
      authorSubjectId: 'teacher-subject',
      authorState: 'active',
      lifecycleStatus: 'accepted',
      visibility: 'visible',
      messageBody: 'Vad tar du med dig från veckans samling?',
      pinned: true,
      createdAt: '2026-07-02T10:00:00Z',
      updatedAt: '2026-07-02T10:00:00Z',
      authorDisplayName: 'Läraren Lo',
      authorAvatarUrl: 'https://media.aveli.test/profile/lo.jpg',
    ),
    ClassroomConversationMessage(
      messageId: 'message-2',
      threadId: 'thread-1',
      messageSequence: 2,
      authorSubjectId: 'learner-subject',
      authorState: 'active',
      lifecycleStatus: 'accepted',
      visibility: 'visible',
      messageBody: 'Jag vill öva långsammare andetag.',
      pinned: false,
      createdAt: '2026-07-02T10:05:00Z',
      updatedAt: '2026-07-02T10:05:00Z',
      authorDisplayName: 'Eleven Rut',
    ),
  ],
  List<ClassroomConversationMessage> pinnedMessages = const [
    ClassroomConversationMessage(
      messageId: 'message-1',
      threadId: 'thread-1',
      messageSequence: 1,
      authorSubjectId: 'teacher-subject',
      authorState: 'active',
      lifecycleStatus: 'accepted',
      visibility: 'visible',
      messageBody: 'Vad tar du med dig från veckans samling?',
      pinned: true,
      createdAt: '2026-07-02T10:00:00Z',
      updatedAt: '2026-07-02T10:00:00Z',
      authorDisplayName: 'Läraren Lo',
      authorAvatarUrl: 'https://media.aveli.test/profile/lo.jpg',
    ),
  ],
}) {
  return ClassroomConversationProjection(
    summary: ClassroomConversationProjectionSummary(
      state: messages.isEmpty ? 'empty' : 'active',
      visibility: 'visible',
      reasonCode: messages.isEmpty
          ? 'conversation_empty'
          : 'conversation_active',
      conversationId: 'conversation-1',
      rootThreadId: 'thread-1',
      lifecycleStatus: 'active',
      unreadCount: unreadCount,
      latestMessageSequence: messages.isEmpty
          ? null
          : messages.last.messageSequence,
      pinnedCount: pinnedMessages.length,
    ),
    messages: messages,
    pinnedMessages: pinnedMessages,
  );
}

class _FakeProfileWindowApi implements ProfileWindowApi {
  _FakeProfileWindowApi();

  final List<String> fetched = <String>[];

  @override
  Future<ProfileWindow> fetch(String userId) async {
    fetched.add(userId);
    return ProfileWindow.fromResponse(<String, Object?>{
      'user_id': userId,
      'state': 'active',
      'display_name': 'Anna Andersson',
      'photo_url': null,
      'bio': 'Jag arbetar med healing sedan 2019.',
      'teacher': null,
      'sections': <String>['identity'],
      'self_view': false,
      'text_bundles': <Object?>[
        <String, Object?>{
          'bundle_id': 'profile_window.v1',
          'locale': 'sv-SE',
          'version': '1',
          'hash': 'abc',
          'texts': <String, String>{'profile_window.close': 'Stäng'},
        },
      ],
    });
  }
}

ClassroomReplay _twoReplays({String? playbackToken}) => _replay(
  items: [
    _replay(playbackToken: playbackToken).items.single,
    ClassroomReplayItem(
      replayId: 'replay-2',
      recordingArtifactId: 'recording-artifact-2',
      title: 'Second Replay',
      description: null,
      displayOrder: 2,
      mediaAssetId: 'media-asset-2',
      mediaType: 'video',
      playbackEndpoint: '/classrooms/classroom-1/replay/replay-2/media',
      playbackToken: playbackToken,
      publishedAt: '2026-07-03T10:00:00Z',
    ),
  ],
);

typedef _ReplayRaceHarness = ({
  _RecordingClassroomEntryViewRepository repository,
  Completer<ClassroomReplay> pending,
  List<VoidCallback> opens,
  List<String> opened,
  List<String> disposed,
});

Future<_ReplayRaceHarness> _mountReplayRace(WidgetTester tester) async {
  final opened = <String>[];
  final disposed = <String>[];
  overrideReplayPlayerSurfaceForTesting(
    (uri, title) => _ReplayEngineProbe(
      onStart: () => opened.add(uri.path),
      onDispose: () => disposed.add(uri.path),
    ),
  );
  addTearDown(() => overrideReplayPlayerSurfaceForTesting(null));
  final pending = Completer<ClassroomReplay>();
  final repository = _RecordingClassroomEntryViewRepository()
    ..replayProjectionPending = pending;
  await _pumpClassroomPage(
    tester,
    _entryView(replay: _twoReplays()),
    size: const Size(820, 1400),
    repositoryOverride: repository,
  );
  return (
    repository: repository,
    pending: pending,
    opens: [
      for (final id in ['replay-1', 'replay-2'])
        tester
            .widget<TextButton>(find.byKey(ValueKey('replay-open-$id')))
            .onPressed!,
    ],
    opened: opened,
    disposed: disposed,
  );
}

class _ReplayEngineProbe extends StatefulWidget {
  const _ReplayEngineProbe({required this.onStart, required this.onDispose});
  final VoidCallback onStart;
  final VoidCallback onDispose;
  @override
  State<_ReplayEngineProbe> createState() => _ReplayEngineProbeState();
}

class _ReplayEngineProbeState extends State<_ReplayEngineProbe> {
  @override
  void initState() {
    super.initState();
    widget.onStart();
  }

  @override
  void dispose() {
    widget.onDispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => const SizedBox(height: 100);
}
