import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:ui' show SemanticsAction, Tristate;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_conversation_socket_controller.dart';
import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';
import 'package:aveli/features/classrooms/data/gathering_conversation_moderation_repository.dart';
import 'package:aveli/features/classrooms/data/live_conversation_delivered_message.dart';
import 'package:aveli/features/classrooms/data/live_conversation_socket_boundary.dart';
import 'package:aveli/features/classrooms/presentation/live_conversation_register.dart';
import 'package:aveli/features/community/application/profile_window_providers.dart';
import 'package:aveli/features/community/data/profile_window_api.dart';
import 'package:aveli/features/community/data/profile_window_model.dart';
import 'package:aveli/shared/widgets/app_avatar.dart';
import 'package:aveli/shared/widgets/profile_window_sheet.dart';

import '../features/community/profile_window_test_fixtures.dart';


const _classroomId = 'classroom-1';
const _gatheringId = '1ea176bd-8413-5307-a654-dad27cf25525';
const _learnerId = '5fd2bdd6-e10e-5cee-8fac-3f4d43b8f9cd';

const _honestMessage =
    'Du följer lektionen live. Just nu kan du läsa samtalet men inte skriva.';

const _authoringAvailable = ClassroomLiveConversationAuthoring(
  state: 'available',
  reasonCode: 'authoring_available',
  authoritySource: 'classroom_access_authority',
);

const _authoringDenied = ClassroomLiveConversationAuthoring(
  state: 'read_only',
  reasonCode: 'deny_beta_classroom_mutation',
  authoritySource: 'capability_route_registry',
  message: _honestMessage,
);

const _moderationUnavailable = ClassroomLiveConversationModeration(
  state: 'unavailable',
  reasonCode: 'subject_does_not_own_parent_gathering',
  authoritySource: 'gathering_teacher_ownership',
);

const _moderationAvailable = ClassroomLiveConversationModeration(
  state: 'available',
  reasonCode: 'gathering_owner_moderation_available',
  authoritySource: 'gathering_teacher_ownership',
);

final class _FakeLink implements LiveConversationSocketLink {
  final StreamController<Object?> _inbound = StreamController<Object?>();
  final List<String> sent = <String>[];
  int? _closeCode;

  @override
  Stream<Object?> get inbound => _inbound.stream;

  @override
  int? get closeCode => _closeCode;

  @override
  void send(String frame) => sent.add(frame);

  @override
  Future<void> close() async {
    if (!_inbound.isClosed) await _inbound.close();
  }

  void deliver(Object? frame) => _inbound.add(frame);

  Future<void> remoteClose(int code) async {
    _closeCode = code;
    if (!_inbound.isClosed) await _inbound.close();
  }
}

final class _RecordingBoundary implements LiveConversationSocketBoundary {
  final List<_FakeLink> links = <_FakeLink>[];

  @override
  Future<LiveConversationSocketLink> connect({
    required Uri endpoint,
    required String authorization,
  }) async {
    final link = _FakeLink();
    links.add(link);
    return link;
  }
}

String _deliveryFrame({
  required int messageSequence,
  String messageBody = 'Hej allihop.',
  String visibilityState = 'accepted',
  String authorState = 'active',
  String? authorSubjectId = _learnerId,
  String authorDisplayName = 'Rut Elev',
  String? authorAvatarUrl,
}) {
  return jsonEncode(<String, Object?>{
    'type': liveConversationDeliveryFrameType,
    'gathering_id': _gatheringId,
    'message': <String, Object?>{
      'message_id': 'message-$messageSequence',
      'message_sequence': messageSequence,
      'author_subject_id': authorSubjectId,
      'author_state': authorState,
      'author_display': <String, Object?>{
        'display_name': authorDisplayName,
        'avatar_url': authorAvatarUrl,
      },
      'visibility_state': visibilityState,
      'message_body': visibilityState == 'redacted' || visibilityState == 'deleted'
          ? null
          : messageBody,
      'created_at': '2026-08-04T12:00:00+00:00',
      'updated_at': '2026-08-04T12:00:00+00:00',
    },
  });
}

class _RegisterHarness {
  _RegisterHarness(this.boundary, this.controller);

  final _RecordingBoundary boundary;
  final LiveConversationSocketController controller;

  _FakeLink get link => boundary.links.single;
}

Future<_RegisterHarness> _pumpRegister(
  WidgetTester tester, {
  Size size = const Size(500, 900),
  ClassroomLiveConversationAuthoring authoring = _authoringDenied,
  ClassroomLiveConversationModeration moderation = _moderationUnavailable,
  String? gatheringId,
  NavigatorObserver? navigationObserver,
  List<Override> extraOverrides = const <Override>[],
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  final boundary = _RecordingBoundary();
  final controller = LiveConversationSocketController(
    classroomId: _classroomId,
    boundary: boundary,
    resolveEndpoint: (afterMessageSequence) => liveConversationSocketEndpoint(
      apiBaseUrl: Uri.parse('https://api.example.test'),
      classroomId: _classroomId,
    ),
    readCredential: () async => 'access-token',
    authoringSubjectId: _learnerId,
  );
  addTearDown(controller.disposeSocket);

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        liveConversationSocketControllerProvider.overrideWith(
          (ref, classroomId) => controller,
        ),
        ...extraOverrides,
      ],
      child: MaterialApp(
        navigatorObservers: [
          if (navigationObserver != null) navigationObserver,
        ],
        home: Scaffold(
          body: LiveConversationRegister(
            classroomId: _classroomId,
            authoring: authoring,
            moderation: moderation,
            gatheringId: gatheringId,
          ),
        ),
      ),
    ),
  );
  await tester.pump();
  await tester.pump(Duration.zero);
  return _RegisterHarness(boundary, controller);
}

Future<void> _deliver(WidgetTester tester, _FakeLink link, String frame) async {
  link.deliver(frame);
  await tester.pump();
  await tester.pump(Duration.zero);
  await tester.pump();
}

List<String> _renderedBodies(WidgetTester tester) {
  final texts = tester.widgetList<Text>(
    find.descendant(
      of: find.byKey(const ValueKey<String>('live-conversation-register-list')),
      matching: find.byType(Text),
    ),
  );
  return texts.map((text) => text.data ?? '').toList();
}

List<String> _allRenderedText(WidgetTester tester) {
  return tester
      .widgetList<Text>(find.byType(Text))
      .map((text) => text.data ?? '')
      .where((text) => text.isNotEmpty)
      .toList();
}

ScrollPosition _registerScrollPosition(WidgetTester tester) {
  final list = find.byKey(
    const ValueKey<String>('live-conversation-register-list'),
  );
  final scrollable = find.descendant(
    of: list,
    matching: find.byType(Scrollable),
  );
  return tester.state<ScrollableState>(scrollable).position;
}

void _expectOnlyAvatarReadControl(
  WidgetTester tester, {
  required Finder scope,
  required String avatarKey,
}) {
  final trigger = find.descendant(of: scope, matching: find.byType(ProfileWindowTrigger));
  expect(trigger, findsOneWidget);
  expect(tester.widget<ProfileWindowTrigger>(trigger).userId, _learnerId);
  expect(find.descendant(of: trigger, matching: find.byKey(ValueKey<String>(avatarKey))), findsOneWidget);
  final ink = find.descendant(of: trigger, matching: find.byType(InkWell));
  expect(ink, findsOneWidget);
  expect(tester.widget<InkWell>(ink).key, const ValueKey<String>('profile-window-trigger-$_learnerId'));
  final controlKinds = find.byWidgetPredicate((widget) => widget is InkResponse || widget is GestureDetector);
  expect(
    find.descendant(of: scope, matching: controlKinds).evaluate().toSet(),
    unorderedEquals(find.descendant(of: trigger, matching: controlKinds).evaluate().toSet()),
  );
}

void main() {
  testWidgets('a tap on a message avatar opens the author profile window '
      '(T-E07)', (tester) async {
    final api = _FakeProfileWindowApi();
    final harness = await _pumpRegister(
      tester,
      extraOverrides: [
        ...windowReadOverrides(),
        profileWindowApiProvider.overrideWithValue(api),
        profileWindowAvailableProvider.overrideWithValue(true),
      ],
    );
    await _deliver(tester, harness.link, _deliveryFrame(messageSequence: 1));
    await tester.tap(
      find.byKey(const ValueKey<String>('live-register-avatar-message-1')),
    );
    await tester.pumpAndSettle();
    expect(api.fetched, <String>[_learnerId]);
    expect(find.byKey(const ValueKey<String>('profile-window')), findsOneWidget);
    expect(find.text('Elev sedan 2026.'), findsOneWidget);
  });

  testWidgets('Four items fit and the fifth opens a window', (tester) async {
    final harness = await _pumpRegister(tester);

    for (var sequence = 1; sequence <= 4; sequence += 1) {
      await _deliver(
        tester,
        harness.link,
        _deliveryFrame(
          messageSequence: sequence,
          messageBody: 'Fönsterrad $sequence.',
        ),
      );
    }

    final position = _registerScrollPosition(tester);
    for (var sequence = 1; sequence <= 4; sequence += 1) {
      expect(find.text('Fönsterrad $sequence.'), findsOneWidget);
    }
    expect(position.maxScrollExtent, 0);

    await _deliver(
      tester,
      harness.link,
      _deliveryFrame(messageSequence: 5, messageBody: 'Fönsterrad 5.'),
    );

    expect(position.maxScrollExtent, greaterThan(0));
  });

  testWidgets('The fifth item remains accessible', (tester) async {
    final harness = await _pumpRegister(tester);

    for (var sequence = 1; sequence <= 5; sequence += 1) {
      await _deliver(
        tester,
        harness.link,
        _deliveryFrame(
          messageSequence: sequence,
          messageBody: 'Rullrad $sequence.',
        ),
      );
    }

    final position = _registerScrollPosition(tester);
    expect(position.maxScrollExtent, greaterThan(0));
    expect(find.text('Rullrad 5.'), findsOneWidget);

    position.jumpTo(0);
    await tester.pump();

    expect(find.text('Rullrad 1.'), findsOneWidget);
  });

  testWidgets('The list displays without truncation', (tester) async {
    final harness = await _pumpRegister(tester);

    for (var sequence = 1; sequence <= 12; sequence += 1) {
      await _deliver(
        tester,
        harness.link,
        _deliveryFrame(
          messageSequence: sequence,
          messageBody: 'Levererad rad $sequence.',
        ),
      );
    }

    final list = tester.widget<ListView>(
      find.byKey(const ValueKey<String>('live-conversation-register-list')),
    );
    expect(list.childrenDelegate.estimatedChildCount, 12);
  });

  testWidgets('the conversation arrives on its own, in canonical order', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester);

    expect(harness.boundary.links, hasLength(1));
    expect(find.textContaining('Samtalet är stilla just nu'), findsOneWidget);

    await _deliver(tester, harness.link, _deliveryFrame(
      messageSequence: 1,
      messageBody: 'Först.',
    ));
    await _deliver(tester, harness.link, _deliveryFrame(
      messageSequence: 2,
      messageBody: 'Sedan.',
    ));

    final bodies = _renderedBodies(tester);
    expect(bodies, contains('Först.'));
    expect(bodies, contains('Sedan.'));
    expect(bodies.indexOf('Först.'), lessThan(bodies.indexOf('Sedan.')));
    expect(harness.link.sent, isEmpty);
  });

  testWidgets('a message that arrives out of order renders in sequence', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester);

    await _deliver(tester, harness.link, _deliveryFrame(
      messageSequence: 3,
      messageBody: 'Tredje.',
    ));
    await _deliver(tester, harness.link, _deliveryFrame(
      messageSequence: 1,
      messageBody: 'Första.',
    ));
    await _deliver(tester, harness.link, _deliveryFrame(
      messageSequence: 2,
      messageBody: 'Andra.',
    ));

    final bodies = _renderedBodies(tester);
    expect(bodies.indexOf('Första.'), lessThan(bodies.indexOf('Andra.')));
    expect(bodies.indexOf('Andra.'), lessThan(bodies.indexOf('Tredje.')));
  });

  testWidgets('a gap filled later lands in its place, and nothing is lost', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester);

    for (final sequence in <int>[4, 5]) {
      await _deliver(tester, harness.link, _deliveryFrame(
        messageSequence: sequence,
        messageBody: 'Efter $sequence.',
      ));
    }
    for (final sequence in <int>[1, 2, 3]) {
      await _deliver(tester, harness.link, _deliveryFrame(
        messageSequence: sequence,
        messageBody: 'Lucka $sequence.',
      ));
    }

    final position = _registerScrollPosition(tester);
    position.jumpTo(0);
    await tester.pump();

    final bodies = _renderedBodies(tester);
    position.jumpTo(position.maxScrollExtent);
    await tester.pump();
    for (final body in _renderedBodies(tester)) {
      if (!bodies.contains(body)) bodies.add(body);
    }
    for (final expected in <String>[
      'Lucka 1.',
      'Lucka 2.',
      'Lucka 3.',
      'Efter 4.',
      'Efter 5.',
    ]) {
      expect(bodies, contains(expected));
    }
    expect(bodies.indexOf('Lucka 3.'), lessThan(bodies.indexOf('Efter 4.')));
  });

  testWidgets('the newest message is visible without the learner acting', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester, size: const Size(500, 400));

    for (var sequence = 1; sequence <= 12; sequence += 1) {
      await _deliver(
        tester,
        harness.link,
        _deliveryFrame(
          messageSequence: sequence,
          messageBody: 'Rad $sequence.',
        ),
      );
    }
    await tester.pump();

    expect(find.text('Rad 12.'), findsOneWidget);
  });

  testWidgets(
    'new tail messages wait when the teacher is reading earlier messages',
    (tester) async {
      final harness = await _pumpRegister(
        tester,
        size: const Size(500, 400),
        authoring: _authoringAvailable,
      );
      for (var sequence = 1; sequence <= 24; sequence += 1) {
        await _deliver(
          tester,
          harness.link,
          _deliveryFrame(
            messageSequence: sequence,
            messageBody: 'Rad $sequence.',
          ),
        );
      }

      final list = find.byKey(
        const ValueKey<String>('live-conversation-register-list'),
      );
      final position = _registerScrollPosition(tester);
      expect(position.pixels, closeTo(position.maxScrollExtent, 0.01));
      await tester.drag(list, const Offset(0, 220));
      await tester.pump();
      expect(position.pixels, lessThan(position.maxScrollExtent));
      final pausedOffset = position.pixels;

      await _deliver(
        tester,
        harness.link,
        _deliveryFrame(messageSequence: 25, messageBody: 'En ny svans.'),
      );

      expect(position.pixels, closeTo(pausedOffset, 0.01));
      final indicator = find.byKey(
        const ValueKey<String>('live-conversation-new-message-indicator'),
      );
      expect(indicator, findsOneWidget);
      expect(find.text('1 nytt meddelande'), findsOneWidget);
      await _deliver(
        tester,
        harness.link,
        _deliveryFrame(messageSequence: 26, messageBody: 'Ännu en ny svans.'),
      );
      expect(position.pixels, closeTo(pausedOffset, 0.01));
      expect(find.text('2 nya meddelanden'), findsOneWidget);
      final semantics = tester.ensureSemantics();
      try {
        final data = tester.getSemantics(indicator);
        expect(data.label, '2 nya meddelanden. Gå till senaste.');
        expect(data.getSemanticsData().hasAction(SemanticsAction.tap), isTrue);
      } finally {
        semantics.dispose();
      }

      await tester.tap(indicator);
      await tester.pump();
      expect(position.pixels, closeTo(position.maxScrollExtent, 0.01));
      expect(indicator, findsNothing);

      await _deliver(
        tester,
        harness.link,
        _deliveryFrame(messageSequence: 27, messageBody: 'Följs igen.'),
      );
      expect(position.pixels, closeTo(position.maxScrollExtent, 0.01));
      expect(indicator, findsNothing);
    },
  );

  testWidgets('recovered older gaps are not announced as new messages', (
    tester,
  ) async {
    final harness = await _pumpRegister(
      tester,
      size: const Size(500, 400),
      authoring: _authoringAvailable,
    );
    for (var sequence = 4; sequence <= 24; sequence += 1) {
      await _deliver(
        tester,
        harness.link,
        _deliveryFrame(
          messageSequence: sequence,
          messageBody: 'Rad $sequence.',
        ),
      );
    }

    final list = find.byKey(
      const ValueKey<String>('live-conversation-register-list'),
    );
    final position = _registerScrollPosition(tester);
    await tester.drag(list, const Offset(0, 220));
    await tester.pump();
    expect(position.pixels, lessThan(position.maxScrollExtent));

    await _deliver(
      tester,
      harness.link,
      _deliveryFrame(messageSequence: 1, messageBody: 'Återfylld lucka.'),
    );

    expect(position.pixels, lessThan(position.maxScrollExtent));
    expect(
      find.byKey(
        const ValueKey<String>('live-conversation-new-message-indicator'),
      ),
      findsNothing,
    );
    expect(find.textContaining('nytt meddelande'), findsNothing);
    expect(find.textContaining('nya meddelanden'), findsNothing);
  });

  testWidgets('name and avatar are rendered from the projection', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester);

    await _deliver(tester, harness.link, _deliveryFrame(
      messageSequence: 1,
      authorDisplayName: 'Rut Elev',
      authorAvatarUrl: 'https://media.aveli.test/rut.jpg',
    ));

    expect(find.text('Rut Elev'), findsOneWidget);
    final avatar = tester.widget<AppAvatar>(
      find.byKey(const ValueKey<String>('live-register-avatar-message-1')),
    );
    expect(avatar.url, 'https://media.aveli.test/rut.jpg');
    expect(find.text('Deltagare'), findsNothing);
  });

  testWidgets('an author the backend could not name is still named by it', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester);

    await _deliver(tester, harness.link, _deliveryFrame(
      messageSequence: 1,
      authorDisplayName: 'Deltagare',
    ));

    expect(find.text('Deltagare'), findsOneWidget);
    final avatar = tester.widget<AppAvatar>(
      find.byKey(const ValueKey<String>('live-register-avatar-message-1')),
    );
    expect(avatar.url, isNull);
  });

  testWidgets('a tombstoned author renders anonymized', (tester) async {
    final harness = await _pumpRegister(tester);

    await _deliver(tester, harness.link, _deliveryFrame(
      messageSequence: 1,
      messageBody: 'Jag skrev det här.',
      authorState: 'tombstoned',
      authorSubjectId: null,
      authorDisplayName: 'Borttaget konto',
    ));

    expect(find.text('Borttaget konto'), findsOneWidget);
    expect(find.text('Jag skrev det här.'), findsOneWidget);
    final avatar = tester.widget<AppAvatar>(
      find.byKey(const ValueKey<String>('live-register-avatar-message-1')),
    );
    expect(avatar.url, isNull);
  });

  testWidgets('a removed message is described in the room\'s own words', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester);

    await _deliver(tester, harness.link, _deliveryFrame(
      messageSequence: 1,
      visibilityState: 'deleted',
    ));
    await _deliver(tester, harness.link, _deliveryFrame(
      messageSequence: 2,
      visibilityState: 'redacted',
    ));

    expect(find.text('En reflektion har tagits bort.'), findsOneWidget);
    expect(find.text('En reflektion visas inte längre.'), findsOneWidget);
    for (final technical in <String>[
      'deleted',
      'redacted',
      'hidden',
      'accepted',
      'visibility_state',
      'tombstoned',
    ]) {
      expect(find.textContaining(technical), findsNothing);
    }
  });

  testWidgets('a message the backend hid is carried, not filtered', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester);

    await _deliver(tester, harness.link, _deliveryFrame(
      messageSequence: 1,
      visibilityState: 'hidden',
      messageBody: 'Bara läraren ser detta.',
    ));

    expect(find.text('Bara läraren ser detta.'), findsOneWidget);
  });

  testWidgets('a redelivered message appears once, in one place', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester);

    for (var i = 0; i < 3; i += 1) {
      await _deliver(tester, harness.link, _deliveryFrame(
        messageSequence: 1,
        messageBody: 'En gång.',
      ));
    }

    expect(find.text('En gång.'), findsOneWidget);
  });

  testWidgets('a closed socket removes nothing from the register', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester);

    await _deliver(tester, harness.link, _deliveryFrame(
      messageSequence: 1,
      messageBody: 'Kvar.',
    ));
    await harness.link.remoteClose(4001);
    await tester.pump();
    await tester.pump(Duration.zero);

    expect(find.text('Kvar.'), findsOneWidget);
    expect(harness.boundary.links, hasLength(1));
  });

  testWidgets('an unrecognised frame is read as nothing at all', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester);

    await _deliver(tester, harness.link, _deliveryFrame(
      messageSequence: 1,
      messageBody: 'Det enda.',
    ));
    for (final frame in <String>[
      jsonEncode(<String, Object?>{'type': 'gathering_conversation.typing'}),
      jsonEncode(<String, Object?>{
        'type': liveConversationDeliveryFrameType,
        'message': <String, Object?>{'message_id': 'x'},
      }),
      'not json at all',
    ]) {
      await _deliver(tester, harness.link, frame);
    }

    expect(find.text('Det enda.'), findsOneWidget);
    expect(
      _renderedBodies(tester).where((body) => body.isNotEmpty).length,
      2, // one author name, one body
    );
  });

  testWidgets('the register offers no read-state action and no moderation', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester, authoring: _authoringAvailable);

    await _deliver(tester, harness.link, _deliveryFrame(messageSequence: 1));
    await _deliver(tester, harness.link, _deliveryFrame(messageSequence: 2));

    expect(find.textContaining('Markera läst'), findsNothing);
    expect(find.textContaining('ny reflektion'), findsNothing);
    expect(find.textContaining('nya reflektioner'), findsNothing);
    expect(find.textContaining('Fäst'), findsNothing);
    expect(find.textContaining('Ta bort'), findsNothing);
    expect(harness.link.sent, isEmpty);
  });

  testWidgets('the register is never a destination of its own', (tester) async {
    final harness = await _pumpRegister(
      tester,
      extraOverrides: [profileWindowAvailableProvider.overrideWithValue(true)],
    );

    await _deliver(tester, harness.link, _deliveryFrame(messageSequence: 1));

    expect(find.byType(Navigator), findsOneWidget); // the app's own, not one here
    _expectOnlyAvatarReadControl(
      tester,
      scope: find.byKey(const ValueKey<String>('live-conversation-register')),
      avatarKey: 'live-register-avatar-message-1',
    );
    for (final word in <String>['Chatt', 'Forum', 'Kanal', 'Tråd', 'Flöde']) {
      expect(find.textContaining(word), findsNothing);
    }
  });


  testWidgets('where authoring is permitted, writing submits over the socket', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester, authoring: _authoringAvailable);

    await _deliver(tester, harness.link, _deliveryFrame(messageSequence: 1));
    expect(harness.link.sent, isEmpty);

    await tester.enterText(
      find.byKey(const ValueKey<String>('live-conversation-composer-input')),
      'Jag vill dela en tanke.',
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('live-conversation-composer-send')),
    );
    await tester.pump();
    await tester.pump(Duration.zero);

    expect(harness.link.sent, hasLength(1));
    final frame = jsonDecode(harness.link.sent.single) as Map<String, dynamic>;
    expect(frame['type'], liveConversationIntentFrameType);
    expect(frame['message_body'], 'Jag vill dela en tanke.');
    expect(frame.keys.toSet(), <String>{'type', 'message_body'});

    expect(_renderedBodies(tester), isNot(contains('Jag vill dela en tanke.')));
  });

  testWidgets('where authoring is denied, the register reads and says why', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester, authoring: _authoringDenied);

    await _deliver(tester, harness.link, _deliveryFrame(
      messageSequence: 1,
      messageBody: 'Läraren talar.',
    ));

    expect(find.text('Läraren talar.'), findsOneWidget);
    expect(find.text(_honestMessage), findsOneWidget);

    expect(find.byType(TextField), findsNothing);
    expect(
      find.byKey(const ValueKey<String>('live-conversation-composer')),
      findsNothing,
    );
    expect(
      find.byKey(const ValueKey<String>('live-conversation-composer-send')),
      findsNothing,
    );
    expect(find.byType(TextButton), findsNothing);
    expect(find.byType(ElevatedButton), findsNothing);
    expect(harness.link.sent, isEmpty);
  });

  testWidgets('no reachable state is silent and none invents recovery copy', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester, authoring: _authoringDenied);
    await _deliver(tester, harness.link, _deliveryFrame(messageSequence: 1));

    final rendered = _allRenderedText(tester);
    expect(rendered, contains(_honestMessage));

    for (final invented in <String>[
      'Försök igen',
      'Försök på nytt',
      'Uppdatera',
      'Ladda om',
      'Kontakta',
      'support',
      'Tyvärr',
      'Något gick fel',
      'beta',
      'segment',
      'behörighet',
      'read_only',
      'deny_beta_classroom_mutation',
      'capability_route_registry',
    ]) {
      expect(
        rendered.where((text) => text.contains(invented)),
        isEmpty,
        reason: 'the surface must author no copy of its own: $invented',
      );
    }
  });

  testWidgets('denied authoring permits only the avatar read lens', (
    tester,
  ) async {
    final api = _FakeProfileWindowApi();
    final moderation = _FakeModerationRepository();
    final navigation = _NavigationProbe();
    final harness = await _pumpRegister(
      tester,
      authoring: _authoringDenied,
      navigationObserver: navigation,
      extraOverrides: [
        ...windowReadOverrides(),
        profileWindowApiProvider.overrideWithValue(api),
        profileWindowAvailableProvider.overrideWithValue(true),
        gatheringConversationModerationRepositoryProvider.overrideWithValue(
          moderation,
        ),
      ],
    );
    for (var sequence = 1; sequence <= 6; sequence++) {
      await _deliver(
        tester,
        harness.link,
        _deliveryFrame(messageSequence: sequence, messageBody: 'Rad $sequence'),
      );
    }
    final row = find.byKey(
      const ValueKey<String>('live-register-message-message-6'),
    );
    final avatar = find.byKey(
      const ValueKey<String>('live-register-avatar-message-6'),
    );
    await tester.ensureVisible(avatar);
    await tester.pumpAndSettle();
    final scroll = _registerScrollPosition(tester);
    final offset = scroll.pixels;
    final messages = List<LiveConversationDeliveredMessage>.of(
      harness.controller.state.deliveredMessages,
    );
    final baseRoute = navigation.pushed.single;

    _expectOnlyAvatarReadControl(
      tester,
      scope: row,
      avatarKey: 'live-register-avatar-message-6',
    );
    final trigger = find.descendant(of: row, matching: find.byType(InkWell));
    final node = tester.getSemantics(trigger);
    final data = node.getSemanticsData();
    expect(data.label, 'Rut Elev');
    expect(data.flagsCollection.isButton, isTrue);
    expect(data.flagsCollection.isFocused, isNot(Tristate.none));
    expect(data.hasAction(SemanticsAction.tap), isTrue);
    expect(find.byType(IconButton), findsNothing);
    expect(find.byType(EditableText), findsNothing);
    expect(find.text(_honestMessage), findsOneWidget);

    await tester.tap(find.descendant(of: row, matching: find.text('Rut Elev')));
    await tester.tap(find.text('Rad 6'));
    await tester.pumpAndSettle();
    expect(api.fetched, isEmpty);
    expect(navigation.pushed, [baseRoute]);

    node.owner!.performAction(node.id, SemanticsAction.tap);
    await tester.pumpAndSettle();
    expect(api.fetched, <String>[_learnerId]);
    expect(find.byKey(const ValueKey<String>('profile-window')), findsOneWidget);
    expect(navigation.pushed, hasLength(2));
    expect(navigation.pushed.last, isA<PopupRoute<dynamic>>());
    expect(navigation.pushed.last.settings.name, isNull);
    expect(harness.link.sent, isEmpty);
    expect(moderation.calls, isEmpty);
    expect(harness.controller.state.deliveredMessages, messages);

    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey<String>('profile-window')), findsNothing);
    expect(baseRoute.isCurrent, isTrue);
    expect(navigation.popped, [navigation.pushed.last]);
    expect(_registerScrollPosition(tester), same(scroll));
    expect(scroll.pixels, offset);
    expect(harness.controller.state.deliveredMessages, messages);
    expect(harness.link.sent, isEmpty);
    expect(moderation.calls, isEmpty);
    expect(find.text(_honestMessage), findsOneWidget);
  });

  for (final author in <(String, String?)>[
    ('active', null),
    ('active', ''),
    ('active', '   '),
    ('tombstoned', null),
    ('tombstoned', _learnerId),
    ('unrecognized', _learnerId),
  ]) {
    testWidgets('no profile gesture for author $author', (tester) async {
      final api = _FakeProfileWindowApi();
      final harness = await _pumpRegister(
        tester,
        extraOverrides: [
          ...windowReadOverrides(),
          profileWindowApiProvider.overrideWithValue(api),
          profileWindowAvailableProvider.overrideWithValue(true),
        ],
      );
      await _deliver(
        tester,
        harness.link,
        _deliveryFrame(
          messageSequence: 1,
          authorState: author.$1,
          authorSubjectId: author.$2,
          authorDisplayName: author.$1 == 'tombstoned'
              ? 'Borttaget konto'
              : 'Rut Elev',
        ),
      );
      final row = find.byKey(
        const ValueKey<String>('live-register-message-message-1'),
      );
      expect(
        find.descendant(of: row, matching: find.byType(GestureDetector)),
        findsNothing,
      );
      expect(find.descendant(of: row, matching: find.byType(ProfileWindowTrigger)), findsNothing);
      expect(find.descendant(of: row, matching: find.byType(InkWell)), findsNothing);
      await tester.tap(
        find.byKey(const ValueKey<String>('live-register-avatar-message-1')),
      );
      await tester.pumpAndSettle();
      expect(api.fetched, isEmpty);
      expect(harness.link.sent, isEmpty);
      expect(find.byKey(const ValueKey<String>('profile-window')), findsNothing);
      expect(find.text('Hej allihop.'), findsOneWidget);
    });
  }

  testWidgets('an empty composer submits nothing', (tester) async {
    final harness = await _pumpRegister(tester, authoring: _authoringAvailable);

    await tester.enterText(
      find.byKey(const ValueKey<String>('live-conversation-composer-input')),
      '   ',
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('live-conversation-composer-send')),
    );
    await tester.pump();
    await tester.pump(Duration.zero);

    expect(harness.link.sent, isEmpty);
  });

  testWidgets('an intent that never left keeps what was written', (
    tester,
  ) async {
    final harness = await _pumpRegister(tester, authoring: _authoringAvailable);
    await harness.link.remoteClose(4001);
    await tester.pump();
    await tester.pump(Duration.zero);

    await tester.enterText(
      find.byKey(const ValueKey<String>('live-conversation-composer-input')),
      'Kom fram aldrig.',
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('live-conversation-composer-send')),
    );
    await tester.pump();
    await tester.pump(Duration.zero);

    expect(harness.link.sent, isEmpty);
    expect(find.text('Kom fram aldrig.'), findsOneWidget);
    for (final invented in <String>['gick fel', 'Försök', 'anslut', 'nätverk']) {
      expect(find.textContaining(invented), findsNothing);
    }
  });

  testWidgets('a full register in a short viewport still shows the composer', (
    tester,
  ) async {
    final harness = await _pumpRegister(
      tester,
      size: const Size(500, 400),
      authoring: _authoringAvailable,
    );
    for (var sequence = 1; sequence <= 12; sequence += 1) {
      await _deliver(tester, harness.link, _deliveryFrame(
        messageSequence: sequence,
        messageBody: 'Rad $sequence.',
      ));
    }
    await tester.pump();

    expect(tester.takeException(), isNull);
    expect(
      find.byKey(const ValueKey<String>('live-conversation-composer')),
      findsOneWidget,
    );
  });

  testWidgets('a full register in a short viewport still shows the message', (
    tester,
  ) async {
    final harness = await _pumpRegister(
      tester,
      size: const Size(500, 400),
      authoring: _authoringDenied,
    );
    for (var sequence = 1; sequence <= 12; sequence += 1) {
      await _deliver(tester, harness.link, _deliveryFrame(
        messageSequence: sequence,
        messageBody: 'Rad $sequence.',
      ));
    }
    await tester.pump();

    expect(tester.takeException(), isNull);
    expect(find.text(_honestMessage), findsOneWidget);
  });

  test('the surface computes no eligibility and authors no read-only copy', () {
    final source = File(
      'lib/features/classrooms/presentation/live_conversation_register.dart',
    ).readAsStringSync();
    final code = source
        .split('\n')
        .where((line) => !line.trimLeft().startsWith('///'))
        .where((line) => !line.trimLeft().startsWith('//'))
        .join('\n');

    for (final forbidden in <String>[
      'ios_external_beta_readonly',
      'canonical_production_web',
      'untrusted',
      'deny_beta',
      'capability',
      'buildChannel',
      'segment',
      'role ==',
      'isTeacher',
      'isLearner',
      'accessDecision',
      'kan du läsa',
      'Just nu kan du',
    ]) {
      expect(code.contains(forbidden), isFalse, reason: forbidden);
    }

    expect(code.contains('widget.authoring.isAvailable'), isTrue);
    expect(code.contains('widget.authoring.message'), isTrue);
    expect(code.contains('.submitMessageIntent('), isTrue);
  });

  test('the resting Classroom composer is a different surface, untouched', () {
    final page = File(
      'lib/features/classrooms/presentation/classroom_page.dart',
    ).readAsStringSync();

    expect(page.contains('class _ConversationComposer extends StatelessWidget'), isTrue);
    expect(page.contains("ValueKey<String>('conversation-composer')"), isTrue);
    expect(page.contains("ValueKey<String>('conversation-message-input')"), isTrue);
    expect(page.contains("ValueKey<String>('conversation-post-button')"), isTrue);
  });

  test('text is not media: this surface reads no provider grant', () {
    final source = File(
      'lib/features/classrooms/presentation/live_conversation_register.dart',
    ).readAsStringSync();

    for (final forbidden in <String>[
      'canPublish',
      'can_publish',
      'canSubscribe',
      'livekit',
      'LiveKit',
      'Track',
      'camera',
      'mikrofon',
    ]) {
      expect(source.contains(forbidden), isFalse, reason: forbidden);
    }
  });

  group('liveRegisterMessageBody', () {
    LiveConversationDeliveredMessage message({
      required String visibilityState,
      String? messageBody,
    }) {
      return parseLiveConversationDeliveryFrame(
        _deliveryFrame(
          messageSequence: 1,
          visibilityState: visibilityState,
          messageBody: messageBody ?? 'Något.',
        ),
      )!;
    }

    test('renders the projected body when there is one', () {
      expect(
        liveRegisterMessageBody(
          message(visibilityState: 'accepted', messageBody: 'Något.'),
        ),
        'Något.',
      );
    });

    test('says what happened without naming a moderation state', () {
      expect(
        liveRegisterMessageBody(message(visibilityState: 'deleted')),
        'En reflektion har tagits bort.',
      );
      expect(
        liveRegisterMessageBody(message(visibilityState: 'redacted')),
        'En reflektion visas inte längre.',
      );
    });
  });


  group('L4.S9 moderation', () {
    test('the offered actions are exactly GCA-01 §6.1\'s closed set', () {
      expect(liveRegisterModerationActionsFor('accepted'), <
        LiveRegisterModerationAction
      >[
        LiveRegisterModerationAction.hide,
        LiveRegisterModerationAction.redact,
        LiveRegisterModerationAction.delete,
      ]);
      expect(liveRegisterModerationActionsFor('hidden'), <
        LiveRegisterModerationAction
      >[
        LiveRegisterModerationAction.restore,
        LiveRegisterModerationAction.redact,
        LiveRegisterModerationAction.delete,
      ]);
      expect(liveRegisterModerationActionsFor('restored'), <
        LiveRegisterModerationAction
      >[LiveRegisterModerationAction.hide]);
      expect(liveRegisterModerationActionsFor('redacted'), isEmpty);
      expect(liveRegisterModerationActionsFor('deleted'), isEmpty);
      expect(liveRegisterModerationActionsFor('submitted'), isEmpty);
      expect(liveRegisterModerationActionsFor('rejected'), isEmpty);
    });

    test('no label names a visibility state, and none is a pin', () {
      for (final action in LiveRegisterModerationAction.values) {
        final label = liveRegisterModerationActionLabel(action);
        for (final state in const <String>[
          'submitted',
          'accepted',
          'rejected',
          'hidden',
          'redacted',
          'deleted',
          'restored',
        ]) {
          expect(label.toLowerCase().contains(state), isFalse, reason: label);
        }
        expect(label.toLowerCase().contains('fäst'), isFalse);
      }
    });

    testWidgets('a subject who does not own the Gathering is offered nothing', (
      tester,
    ) async {
      final harness = await _pumpRegister(
        tester,
        authoring: _authoringAvailable,
        moderation: _moderationUnavailable,
        gatheringId: _gatheringId,
      );

      await _deliver(tester, harness.link, _deliveryFrame(messageSequence: 1));

      expect(
        find.byKey(
          const ValueKey<String>('live-register-moderation-message-1'),
        ),
        findsNothing,
      );
      expect(find.byIcon(Icons.more_horiz), findsNothing);
      expect(find.text(liveRegisterHiddenMarkerLabel), findsNothing);
    });

    testWidgets(
      'moderation availability without a Gathering offers nothing either',
      (tester) async {
        final harness = await _pumpRegister(
          tester,
          authoring: _authoringAvailable,
          moderation: _moderationAvailable,
        );

        await _deliver(tester, harness.link, _deliveryFrame(messageSequence: 1));

        expect(find.byIcon(Icons.more_horiz), findsNothing);
      },
    );

    testWidgets('the owning teacher is offered the transitions §6.1 authorizes', (
      tester,
    ) async {
      final harness = await _pumpRegister(
        tester,
        authoring: _authoringAvailable,
        moderation: _moderationAvailable,
        gatheringId: _gatheringId,
        extraOverrides: [
          gatheringConversationModerationRepositoryProvider.overrideWithValue(
            _FakeModerationRepository(),
          ),
        ],
      );

      await _deliver(tester, harness.link, _deliveryFrame(messageSequence: 1));

      await tester.tap(find.byIcon(Icons.more_horiz));
      await tester.pumpAndSettle();

      expect(find.text('Göm'), findsOneWidget);
      expect(find.text('Dölj innehållet'), findsOneWidget);
      expect(find.text('Ta bort'), findsOneWidget);
      expect(find.text('Visa igen'), findsNothing);
      expect(find.text('Fäst'), findsNothing);
    });

    testWidgets('the teacher\'s own action is reflected by merge on messageId', (
      tester,
    ) async {
      final repository = _FakeModerationRepository();
      final harness = await _pumpRegister(
        tester,
        authoring: _authoringAvailable,
        moderation: _moderationAvailable,
        gatheringId: _gatheringId,
        extraOverrides: [
          gatheringConversationModerationRepositoryProvider.overrideWithValue(
            repository,
          ),
        ],
      );

      await _deliver(tester, harness.link, _deliveryFrame(messageSequence: 1));
      await _deliver(tester, harness.link, _deliveryFrame(messageSequence: 2));

      repository.next = parseLiveConversationDeliveryFrame(
        _deliveryFrame(messageSequence: 1, visibilityState: 'hidden'),
      );

      await tester.tap(find.byIcon(Icons.more_horiz).first);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Göm'));
      await tester.pumpAndSettle();

      expect(repository.calls, <String>['hide:$_gatheringId:message-1']);

      expect(
        harness.controller.state.deliveredMessages
            .map((message) => message.messageSequence)
            .toList(),
        <int>[1, 2],
      );
      expect(
        harness.controller.state.deliveredMessages.first.visibilityState,
        'hidden',
      );
      expect(harness.controller.state.deliveredMessages.length, 2);
      expect(find.text(liveRegisterHiddenMarkerLabel), findsOneWidget);
    });

    testWidgets('a refused intent changes nothing on the surface', (
      tester,
    ) async {
      final repository = _FakeModerationRepository()..fail = true;
      final harness = await _pumpRegister(
        tester,
        authoring: _authoringAvailable,
        moderation: _moderationAvailable,
        gatheringId: _gatheringId,
        extraOverrides: [
          gatheringConversationModerationRepositoryProvider.overrideWithValue(
            repository,
          ),
        ],
      );

      await _deliver(tester, harness.link, _deliveryFrame(messageSequence: 1));
      final before = harness.controller.state.deliveredMessages;

      await tester.tap(find.byIcon(Icons.more_horiz));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Göm'));
      await tester.pumpAndSettle();

      expect(harness.controller.state.deliveredMessages, before);
      expect(find.text(liveRegisterHiddenMarkerLabel), findsNothing);
      expect(find.textContaining('Försök igen'), findsNothing);
      expect(find.textContaining('kunde inte'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    test('the surface decides no visibility and filters nothing', () {
      final source = File(
        'lib/features/classrooms/presentation/live_conversation_register.dart',
      ).readAsStringSync();
      for (final forbidden in <String>[
        'messages.where(',
        'deliveredMessages.where(',
        '.removeWhere(',
        'messages.skip(',
        'messages.take(',
        'LiveConversationDeliveredMessage(',
      ]) {
        expect(source.contains(forbidden), isFalse, reason: forbidden);
      }
      expect(source.contains('itemCount: messages.length'), isTrue);

      final client = File(
        'lib/features/classrooms/data/'
        'gathering_conversation_moderation_repository.dart',
      ).readAsStringSync();
      for (final forbidden in <String>[
        'visibility_state',
        'next_visibility',
        'lifecycle_status',
        "'/pin'",
        'unpin',
      ]) {
        expect(client.contains(forbidden), isFalse, reason: forbidden);
      }
      expect(client.contains('/studio/gatherings/'), isTrue);
      expect(client.contains("'/classrooms"), isFalse);
      expect(client.contains('classroomId'), isFalse);
    });
  });
}

class _FakeModerationRepository
    implements GatheringConversationModerationRepository {
  final List<String> calls = <String>[];
  LiveConversationDeliveredMessage? next;
  bool fail = false;

  Future<LiveConversationDeliveredMessage> _answer(
    String action,
    String gatheringId,
    String messageId,
  ) async {
    calls.add('$action:$gatheringId:$messageId');
    if (fail) throw StateError('refused');
    final answer = next;
    if (answer == null) throw StateError('no projected answer');
    return answer;
  }

  @override
  Future<LiveConversationDeliveredMessage> hideMessage({
    required String gatheringId,
    required String messageId,
  }) => _answer('hide', gatheringId, messageId);

  @override
  Future<LiveConversationDeliveredMessage> restoreMessage({
    required String gatheringId,
    required String messageId,
  }) => _answer('restore', gatheringId, messageId);

  @override
  Future<LiveConversationDeliveredMessage> redactMessage({
    required String gatheringId,
    required String messageId,
  }) => _answer('redact', gatheringId, messageId);

  @override
  Future<LiveConversationDeliveredMessage> deleteMessage({
    required String gatheringId,
    required String messageId,
  }) => _answer('delete', gatheringId, messageId);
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
      'display_name': 'Rut Elev',
      'photo_url': null,
      'bio': 'Elev sedan 2026.',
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

class _NavigationProbe extends NavigatorObserver {
  final List<Route<dynamic>> pushed = <Route<dynamic>>[];
  final List<Route<dynamic>> popped = <Route<dynamic>>[];

  @override
  void didPush(Route<dynamic> route, Route<dynamic>? previousRoute) {
    pushed.add(route);
  }

  @override
  void didPop(Route<dynamic> route, Route<dynamic>? previousRoute) {
    popped.add(route);
  }
}
