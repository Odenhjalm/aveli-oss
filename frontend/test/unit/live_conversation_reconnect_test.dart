import 'dart:async';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_conversation_socket_controller.dart';
import 'package:aveli/features/classrooms/data/live_conversation_delivered_message.dart';
import 'package:aveli/features/classrooms/data/live_conversation_socket_boundary.dart';

const _classroomId = '12ad1506-7f24-59d0-a9bc-c2bb4af25d63';
const _subjectId = '5fd2bdd6-e10e-5cee-8fac-3f4d43b8f9cd';

final class _FakeLink implements LiveConversationSocketLink {
  _FakeLink();

  final StreamController<Object?> _inbound = StreamController<Object?>();
  final List<String> sent = <String>[];
  int closeCalls = 0;
  int? _closeCode;

  @override
  Stream<Object?> get inbound => _inbound.stream;

  @override
  int? get closeCode => _closeCode;

  @override
  void send(String frame) => sent.add(frame);

  @override
  Future<void> close() async {
    closeCalls += 1;
    if (!_inbound.isClosed) await _inbound.close();
  }

  void deliver(Object? frame) => _inbound.add(frame);

  Future<void> drop({int? code}) async {
    _closeCode = code;
    if (!_inbound.isClosed) await _inbound.close();
  }
}

final class _RecordingBoundary implements LiveConversationSocketBoundary {
  _RecordingBoundary({
    this.failingAttempts = const <int>{},
    this.failFromAttempt,
  });

  final Set<int> failingAttempts;
  final int? failFromAttempt;
  final List<Uri> endpoints = <Uri>[];
  final List<_FakeLink> links = <_FakeLink>[];
  int attempts = 0;

  @override
  Future<LiveConversationSocketLink> connect({
    required Uri endpoint,
    required String authorization,
  }) async {
    attempts += 1;
    endpoints.add(endpoint);
    final fails =
        failingAttempts.contains(attempts) ||
        (failFromAttempt != null && attempts >= failFromAttempt!);
    if (fails) throw StateError('unreachable');
    final link = _FakeLink();
    links.add(link);
    return link;
  }
}

final class _RecordedDelays {
  _RecordedDelays({this.hold = false});

  final bool hold;
  final List<Duration> waited = <Duration>[];
  final List<Completer<void>> _held = <Completer<void>>[];

  Future<void> call(Duration duration) async {
    waited.add(duration);
    if (hold) {
      final completer = Completer<void>();
      _held.add(completer);
      return completer.future;
    }
    await Future<void>.delayed(Duration.zero);
  }

  void release() {
    for (final completer in _held) {
      if (!completer.isCompleted) completer.complete();
    }
    _held.clear();
  }
}

LiveConversationSocketController _controller({
  required _RecordingBoundary boundary,
  required _RecordedDelays delays,
  int maxReconnectAttempts = liveConversationDefaultMaxReconnectAttempts,
  LiveConversationReconnectBackoff backoff =
      liveConversationDefaultReconnectBackoff,
}) {
  return LiveConversationSocketController(
    classroomId: _classroomId,
    boundary: boundary,
    resolveEndpoint: (afterMessageSequence) => liveConversationSocketEndpoint(
      apiBaseUrl: Uri.parse('https://api.example.test'),
      classroomId: _classroomId,
      afterMessageSequence: afterMessageSequence,
    ),
    readCredential: () async => 'access-token',
    authoringSubjectId: _subjectId,
    backoff: backoff,
    maxReconnectAttempts: maxReconnectAttempts,
    delay: delays.call,
  );
}

String _deliveryFrame({
  required int sequence,
  String? messageId,
  String body = 'En reflektion.',
}) {
  return '{"type":"gathering_conversation.message_delivered",'
      '"gathering_id":"1ea176bd-8413-5307-a654-dad27cf25525",'
      '"message":{"message_id":"${messageId ?? 'message-$sequence'}",'
      '"message_sequence":$sequence,'
      '"author_subject_id":"b331f392-8c7b-54c8-9f5e-22fe335c9cc3",'
      '"author_state":"active",'
      '"author_display":{"display_name":"Rut Lärare","avatar_url":null},'
      '"visibility_state":"accepted",'
      '"message_body":"$body",'
      '"created_at":"2026-08-04T12:00:00Z",'
      '"updated_at":"2026-08-04T12:00:00Z"}}';
}

Future<void> _settle() async {
  for (var i = 0; i < 200; i += 1) {
    await Future<void>.delayed(Duration.zero);
  }
}

void main() {
  group('the cursor the client states', () {
    test('is absent when it holds nothing', () {
      expect(
        liveConversationSocketEndpoint(
          apiBaseUrl: Uri.parse('https://api.example.test'),
          classroomId: _classroomId,
        ).toString(),
        'wss://api.example.test/classrooms/$_classroomId/live/conversation',
      );
    });

    test('is the position it already holds when it holds one', () {
      expect(
        liveConversationSocketEndpoint(
          apiBaseUrl: Uri.parse('https://api.example.test'),
          classroomId: _classroomId,
          afterMessageSequence: 4,
        ).toString(),
        'wss://api.example.test/classrooms/$_classroomId'
        '/live/conversation?after_message_sequence=4',
      );
    });

    test('is the only query the endpoint ever carries', () {
      final base = Uri.parse('https://api.example.test/v1?tenant=abc#frag');
      final without = liveConversationSocketEndpoint(
        apiBaseUrl: base,
        classroomId: _classroomId,
      );
      final with_ = liveConversationSocketEndpoint(
        apiBaseUrl: base,
        classroomId: _classroomId,
        afterMessageSequence: 9,
      );

      expect(without.hasQuery, isFalse);
      expect(without.hasFragment, isFalse);
      expect(with_.queryParameters, {'after_message_sequence': '9'});
      expect(with_.hasFragment, isFalse);
      expect(without.path, '/v1/classrooms/$_classroomId/live/conversation');
      expect(with_.path, without.path);

      expect(
        liveConversationSocketEndpoint(
          apiBaseUrl: Uri.parse('http://127.0.0.1:8000/'),
          classroomId: _classroomId,
          afterMessageSequence: 2,
        ).toString(),
        'ws://127.0.0.1:8000/classrooms/$_classroomId'
        '/live/conversation?after_message_sequence=2',
      );
    });

    test('is derived from the delivered items and nothing else', () async {
      final boundary = _RecordingBoundary();
      final delays = _RecordedDelays();
      final controller = _controller(boundary: boundary, delays: delays);
      await controller.open();

      expect(controller.state.gapFreeThroughSequence, 0);
      boundary.links.single.deliver(_deliveryFrame(sequence: 2));
      boundary.links.single.deliver(_deliveryFrame(sequence: 1));
      await _settle();

      expect(controller.state.gapFreeThroughSequence, 2);
      expect(controller.state.lastReceivedSequence, 2);
      await controller.disposeSocket();
    });

    test('is the run it can vouch for, never the highest item held', () async {
      final boundary = _RecordingBoundary();
      final delays = _RecordedDelays();
      final controller = _controller(boundary: boundary, delays: delays);
      await controller.open();

      boundary.links.single.deliver(_deliveryFrame(sequence: 1));
      boundary.links.single.deliver(_deliveryFrame(sequence: 3));
      await _settle();

      expect(controller.state.lastReceivedSequence, 3);
      expect(controller.state.gapFreeThroughSequence, 1);

      await boundary.links.single.drop();
      await _settle();

      expect(
        boundary.endpoints.last.queryParameters['after_message_sequence'],
        '1',
      );
      await controller.disposeSocket();
    });

    test('the refilled hole lands in its place, once', () async {
      final boundary = _RecordingBoundary();
      final delays = _RecordedDelays();
      final controller = _controller(boundary: boundary, delays: delays);
      await controller.open();

      boundary.links.single.deliver(_deliveryFrame(sequence: 1));
      boundary.links.single.deliver(_deliveryFrame(sequence: 3));
      await _settle();
      await boundary.links.first.drop();
      await _settle();

      expect(
        boundary.endpoints.last.queryParameters['after_message_sequence'],
        '1',
      );

      boundary.links.last.deliver(_deliveryFrame(sequence: 2));
      boundary.links.last.deliver(_deliveryFrame(sequence: 3));
      boundary.links.last.deliver(_deliveryFrame(sequence: 4));
      await _settle();

      expect(
        controller.state.deliveredMessages.map((m) => m.messageSequence),
        [1, 2, 3, 4],
      );
      expect(controller.state.gapFreeThroughSequence, 4);
      await controller.disposeSocket();
    });

    test('a run that never began at the first position vouches for nothing', () {
      final held = <LiveConversationDeliveredMessage>[
        LiveConversationDeliveredMessage(
          messageId: 'message-two',
          messageSequence: 2,
          authorSubjectId: _subjectId,
          authorState: 'active',
          authorDisplayName: 'Rut Lärare',
          authorAvatarUrl: null,
          visibilityState: 'accepted',
          messageBody: 'Hej.',
          createdAt: DateTime.utc(2026, 8, 4, 12),
          updatedAt: DateTime.utc(2026, 8, 4, 12),
        ),
      ];
      final state = LiveConversationSocketState(
        classroomId: _classroomId,
        phase: LiveConversationSocketPhase.connected,
        discardedInboundFrames: 0,
        deliveredMessages: held,
        pendingIntents: const <LiveConversationPendingIntent>[],
      );

      expect(state.lastReceivedSequence, 2);
      expect(state.gapFreeThroughSequence, 0);
    });
  });

  group('coming back after a drop', () {
    test('re-establishes on its own, stating where it had got to', () async {
      final boundary = _RecordingBoundary();
      final delays = _RecordedDelays();
      final controller = _controller(boundary: boundary, delays: delays);
      await controller.open();

      boundary.links.single.deliver(_deliveryFrame(sequence: 1));
      boundary.links.single.deliver(_deliveryFrame(sequence: 2));
      await _settle();

      await boundary.links.single.drop();
      await _settle();

      expect(controller.state.phase, LiveConversationSocketPhase.connected);
      expect(boundary.links, hasLength(2));
      expect(
        boundary.endpoints.first.queryParameters,
        isNot(contains('after_message_sequence')),
      );
      expect(
        boundary.endpoints.last.queryParameters['after_message_sequence'],
        '2',
      );
      expect(controller.state.reestablishmentCount, 1);
      expect(boundary.links.last.sent, isEmpty);

      await controller.disposeSocket();
    });

    test('carries every delivered item through the drop', () async {
      final boundary = _RecordingBoundary();
      final delays = _RecordedDelays();
      final controller = _controller(boundary: boundary, delays: delays);
      await controller.open();

      boundary.links.single.deliver(_deliveryFrame(sequence: 1));
      boundary.links.single.deliver(_deliveryFrame(sequence: 2));
      await _settle();
      await boundary.links.first.drop();
      await _settle();

      expect(
        controller.state.deliveredMessages.map((m) => m.messageSequence),
        [1, 2],
      );
      await controller.disposeSocket();
    });

    test('lands the filled gap in its canonical place', () async {
      final boundary = _RecordingBoundary();
      final delays = _RecordedDelays();
      final controller = _controller(boundary: boundary, delays: delays);
      await controller.open();

      boundary.links.single.deliver(_deliveryFrame(sequence: 1));
      await _settle();
      await boundary.links.first.drop();
      await _settle();

      boundary.links.last.deliver(_deliveryFrame(sequence: 2));
      boundary.links.last.deliver(_deliveryFrame(sequence: 3));
      await _settle();

      expect(
        controller.state.deliveredMessages.map((m) => m.messageSequence),
        [1, 2, 3],
      );
      expect(controller.state.lastReceivedSequence, 3);
      await controller.disposeSocket();
    });

    test('settles an overlapping redelivery once, in one place', () async {
      final boundary = _RecordingBoundary();
      final delays = _RecordedDelays();
      final controller = _controller(boundary: boundary, delays: delays);
      await controller.open();

      boundary.links.single.deliver(
        _deliveryFrame(sequence: 2, messageId: 'message-two'),
      );
      await _settle();
      await boundary.links.first.drop();
      await _settle();

      boundary.links.last.deliver(
        _deliveryFrame(sequence: 2, messageId: 'message-two'),
      );
      boundary.links.last.deliver(
        _deliveryFrame(sequence: 3, messageId: 'message-three'),
      );
      await _settle();

      final delivered = controller.state.deliveredMessages;
      expect(delivered.map((m) => m.messageSequence), [2, 3]);
      expect(
        delivered.where((m) => m.messageId == 'message-two'),
        hasLength(1),
      );
      await controller.disposeSocket();
    });

    test('a redelivery never settles a second optimistic intent', () async {
      final delivered = LiveConversationDeliveredMessage(
        messageId: 'message-two',
        messageSequence: 2,
        authorSubjectId: _subjectId,
        authorState: 'active',
        authorDisplayName: 'Rut Lärare',
        authorAvatarUrl: null,
        visibilityState: 'accepted',
        messageBody: 'Hej.',
        createdAt: DateTime.utc(2026, 8, 4, 12),
        updatedAt: DateTime.utc(2026, 8, 4, 12),
      );
      final pending = <LiveConversationPendingIntent>[
        const LiveConversationPendingIntent(localId: 'intent-1', messageBody: 'Hej.'),
        const LiveConversationPendingIntent(localId: 'intent-2', messageBody: 'Hej.'),
      ];

      final afterFirst = reconcileLiveConversationPendingIntents(
        pending,
        delivered,
        authoringSubjectId: _subjectId,
      );
      final afterRedelivery = reconcileLiveConversationPendingIntents(
        afterFirst,
        delivered,
        alreadyDelivered: <LiveConversationDeliveredMessage>[delivered],
        authoringSubjectId: _subjectId,
      );

      expect(afterFirst, hasLength(1));
      expect(afterRedelivery, hasLength(1));
    });
  });

  group('bounded, and never a storm', () {
    test('spaces its attempts by the injected backoff', () async {
      final boundary = _RecordingBoundary(failingAttempts: const {2, 3});
      final delays = _RecordedDelays();
      final controller = _controller(
        boundary: boundary,
        delays: delays,
        backoff: (attempt) => Duration(milliseconds: attempt * 10),
      );
      await controller.open();
      expect(boundary.attempts, 1);

      await boundary.links.single.drop();
      await _settle();

      expect(boundary.attempts, 4);
      expect(delays.waited, const [
        Duration(milliseconds: 10),
        Duration(milliseconds: 20),
        Duration(milliseconds: 30),
      ]);
      expect(controller.state.phase, LiveConversationSocketPhase.connected);
      expect(controller.state.reestablishmentCount, 1);

      await controller.disposeSocket();
    });

    test('an explicit open that is refused is reported, never retried', () async {
      final boundary = _RecordingBoundary(failFromAttempt: 1);
      final delays = _RecordedDelays();
      final controller = _controller(
        boundary: boundary,
        delays: delays,
        backoff: (attempt) => Duration(milliseconds: attempt),
      );

      await controller.open();
      await _settle();

      expect(controller.state.phase, LiveConversationSocketPhase.failed);
      expect(boundary.attempts, 1);
      expect(delays.waited, isEmpty);
      expect(
        controller.state.reasonCode,
        'live_conversation_socket.connect_failed.state_error',
      );

      await controller.disposeSocket();
    });

    test('gives up boundedly when the socket never comes back', () async {
      final boundary = _RecordingBoundary(failFromAttempt: 2);
      final delays = _RecordedDelays();
      final controller = _controller(
        boundary: boundary,
        delays: delays,
        maxReconnectAttempts: 2,
        backoff: (attempt) => Duration(milliseconds: attempt),
      );
      await controller.open();
      await boundary.links.single.drop();
      await _settle();

      expect(boundary.attempts, 3);
      expect(delays.waited, hasLength(2));
      expect(controller.state.phase, LiveConversationSocketPhase.failed);
      expect(
        controller.state.reasonCode,
        'live_conversation_socket.reconnect_exhausted',
      );
      expect(controller.state.reestablishmentCount, 0);
      expect(controller.state.deliveredMessages, isEmpty);

      await controller.disposeSocket();
    });

    test('holds one socket and never two while coming back', () async {
      final boundary = _RecordingBoundary(failingAttempts: const {2});
      final delays = _RecordedDelays();
      final controller = _controller(
        boundary: boundary,
        delays: delays,
        backoff: (attempt) => Duration(milliseconds: attempt),
      );
      await controller.open();
      await boundary.links.single.drop();

      await controller.open();
      await controller.open();
      await _settle();

      expect(boundary.links, hasLength(2));
      expect(boundary.attempts, 3);
      expect(controller.state.phase, LiveConversationSocketPhase.connected);
      expect(controller.state.reestablishmentCount, 1);

      await controller.disposeSocket();
    });
  });

  group('a closure the backend decided is not come back from', () {
    for (final closure in <(String, int)>[
      ('the lesson ended', liveConversationSocketCloseLessonEnded),
      ('eligibility was lost', liveConversationSocketCloseEligibilityLost),
      ('another socket took over', liveConversationSocketCloseSuperseded),
      ('the handshake was refused', liveConversationSocketCloseRefused),
    ]) {
      test('${closure.$1}: nothing reopens it', () async {
        final boundary = _RecordingBoundary();
        final delays = _RecordedDelays();
        final controller = _controller(boundary: boundary, delays: delays);
        await controller.open();

        await boundary.links.single.drop(code: closure.$2);
        await _settle();

        expect(controller.state.phase, LiveConversationSocketPhase.closed);
        expect(controller.state.closeCode, closure.$2);
        expect(boundary.attempts, 1);
        expect(delays.waited, isEmpty);
        expect(controller.state.reestablishmentCount, 0);

        await controller.disposeSocket();
      });
    }

    test('a client close cancels a re-establishment already waiting', () async {
      final boundary = _RecordingBoundary();
      final delays = _RecordedDelays(hold: true);
      final controller = _controller(
        boundary: boundary,
        delays: delays,
        backoff: (attempt) => Duration(milliseconds: attempt),
      );
      await controller.open();
      await boundary.links.single.drop();
      await _settle();

      expect(controller.state.phase, LiveConversationSocketPhase.reconnecting);
      expect(boundary.attempts, 1);

      await controller.close();
      delays.release();
      await _settle();

      expect(boundary.attempts, 1);
      expect(controller.state.phase, LiveConversationSocketPhase.closed);
      expect(
        controller.state.reasonCode,
        'live_conversation_socket.closed_by_client',
      );

      await controller.disposeSocket();
    });

    test('a close inside the window leaves nothing claiming to come back', () async {
      final boundary = _RecordingBoundary();
      final delays = _RecordedDelays(hold: true);
      final controller = _controller(
        boundary: boundary,
        delays: delays,
        backoff: (attempt) => Duration(milliseconds: attempt),
      );
      await controller.open();
      await boundary.links.single.drop();
      await _settle();
      await controller.close();
      delays.release();
      await _settle();

      expect(controller.state.phase, isNot(LiveConversationSocketPhase.reconnecting));
      expect(
        controller.state.reasonCode,
        isNot('live_conversation_socket.reconnecting'),
      );
      await controller.open();
      expect(controller.state.phase, LiveConversationSocketPhase.connected);
      expect(boundary.attempts, 2);

      await controller.disposeSocket();
    });

    test('disposing ends it and nothing comes back afterwards', () async {
      final boundary = _RecordingBoundary();
      final delays = _RecordedDelays(hold: true);
      final controller = _controller(
        boundary: boundary,
        delays: delays,
        backoff: (attempt) => Duration(milliseconds: attempt),
      );
      await controller.open();
      await boundary.links.single.drop();
      await _settle();
      expect(controller.state.phase, LiveConversationSocketPhase.reconnecting);

      await controller.disposeSocket();
      delays.release();
      await _settle();

      expect(boundary.attempts, 1);
      expect(controller.state.phase, LiveConversationSocketPhase.disposed);
    });

    test('names which closures may be come back from', () {
      expect(
        liveConversationSocketMayReconnect(liveConversationSocketCloseLessonEnded),
        isFalse,
      );
      expect(
        liveConversationSocketMayReconnect(
          liveConversationSocketCloseEligibilityLost,
        ),
        isFalse,
      );
      expect(
        liveConversationSocketMayReconnect(liveConversationSocketCloseSuperseded),
        isFalse,
      );
      expect(
        liveConversationSocketMayReconnect(liveConversationSocketCloseRefused),
        isFalse,
      );
      expect(liveConversationSocketMayReconnect(null), isTrue);
      expect(liveConversationSocketMayReconnect(1006), isTrue);
      expect(
        liveConversationSocketMayReconnect(liveConversationSocketCloseTeardown),
        isTrue,
      );
    });
  });

  group('the learner is asked for nothing', () {
    String nonSurfaceCode() {
      return <String>[
        'lib/features/classrooms/application/'
            'live_conversation_socket_controller.dart',
        'lib/features/classrooms/data/live_conversation_socket_boundary.dart',
        'lib/features/classrooms/data/live_conversation_delivered_message.dart',
      ]
          .map((path) => File(path).readAsStringSync())
          .expand((text) => text.split('\n'))
          .where((line) => !line.trimLeft().startsWith('//'))
          .join('\n')
          .toLowerCase();
    }

    String registerCode() {
      return File(
        'lib/features/classrooms/presentation/live_conversation_register.dart',
      )
          .readAsStringSync()
          .split('\n')
          .where((line) => !line.trimLeft().startsWith('//'))
          .join('\n');
    }

    test('no reachable surface of this slice authors recovery copy', () {
      final code = '${nonSurfaceCode()}\n${registerCode().toLowerCase()}';

      for (final forbidden in <String>[
        'ladda om',
        'försök igen',
        'prova igen',
        'återanslut',
        'anslut igen',
        'gå in igen',
        'starta om',
        'kontrollera din',
        'reload',
        'try again',
        'retry',
        'troubleshoot',
        'reconnect now',
        'tap to',
        'tryck för',
      ]) {
        expect(
          code.contains(forbidden),
          isFalse,
          reason: 'no learner-reachable L4.S5 surface may carry "$forbidden"',
        );
      }
    });

    test('nothing beneath the register carries an affordance at all', () {
      final code = nonSurfaceCode();

      for (final forbidden in <String>[
        'elevatedbutton',
        'textbutton',
        'outlinedbutton',
        'filledbutton',
        'iconbutton',
        'gesturedetector',
        'inkwell',
        'ontap',
        'onpressed',
      ]) {
        expect(
          code.contains(forbidden),
          isFalse,
          reason: 'nothing beneath the register may carry "$forbidden"',
        );
      }
    });

    test(
      'the register carries only authoring and local newest navigation affordances',
      () {
        final code = registerCode();

        for (final forbidden in <String>[
          'ElevatedButton',
          'OutlinedButton',
          'FilledButton',
          'IconButton',
          'GestureDetector',
          'InkWell',
        ]) {
          expect(
            code.contains(forbidden),
            isFalse,
            reason: 'the register may carry no "$forbidden"',
          );
        }

        expect('TextButton.icon'.allMatches(code).length, 2);
        expect('onTap:'.allMatches(code).length, 1);
        expect('onPressed:'.allMatches(code).length, 2);
        expect(
          code.contains('onPressed: submitting ? null : onSubmit'),
          isTrue,
        );
        expect(code.contains('.submitMessageIntent('), isTrue);

        final indicatorStart = code.indexOf(
          "'live-conversation-new-message-indicator'",
        );
        expect(indicatorStart, greaterThanOrEqualTo(0));
        final indicatorEnd = code.indexOf(
          'const SizedBox(height: 14)',
          indicatorStart,
        );
        expect(indicatorEnd, greaterThan(indicatorStart));
        final indicatorCode = code.substring(indicatorStart, indicatorEnd);
        expect(indicatorCode.contains('Gå till senaste.'), isTrue);
        expect(indicatorCode.contains('onTap: _resumeFollowing'), isTrue);
        expect(indicatorCode.contains('onPressed: _resumeFollowing'), isTrue);

        final localNavigationStart = code.indexOf(
          'void _scheduleNewestVisible()',
        );
        expect(localNavigationStart, greaterThanOrEqualTo(0));
        final localNavigationEnd = code.indexOf(
          '@override\n  Widget build(BuildContext context)',
          localNavigationStart,
        );
        expect(localNavigationEnd, greaterThan(localNavigationStart));
        final localNavigationCode = code.substring(
          localNavigationStart,
          localNavigationEnd,
        );
        expect(
          localNavigationCode.contains('_scrollController.jumpTo('),
          isTrue,
        );
        expect(localNavigationCode.contains('_followNewest = true'), isTrue);
        expect(
          localNavigationCode.contains('_newTailMessageCount = 0'),
          isTrue,
        );
        final localNavigationLower = localNavigationCode.toLowerCase();
        for (final forbidden in <String>[
          'ref.',
          'widget.',
          '.open(',
          '.submitmessageintent(',
          'repository',
          'provider',
          'socket',
          'reconnect',
          'retry',
          'reload',
          'recover',
          'refresh',
          'invalidate',
        ]) {
          expect(
            localNavigationLower.contains(forbidden),
            isFalse,
            reason: 'newest navigation may carry no "$forbidden" authority',
          );
        }

        expect(code.contains('if (widget.authoring.isAvailable)'), isTrue);
        expect(code.contains('.open()'), isTrue);
        expect('.open()'.allMatches(code).length, 1);
        final codeLower = code.toLowerCase();
        for (final forbidden in <String>[
          'reconnect',
          'retry',
          'reload',
          'recovery',
        ]) {
          expect(codeLower.contains(forbidden), isFalse);
        }
      },
    );

    test('the socket client composes no user-facing sentence at all', () {
      final controllerSource = File(
        'lib/features/classrooms/application/'
        'live_conversation_socket_controller.dart',
      ).readAsStringSync();
      final code = controllerSource
          .split('\n')
          .where((line) => !line.trimLeft().startsWith('//'))
          .join('\n');

      final literals = <String>[
        ...RegExp(r"'([^'\\]*)'").allMatches(code).map((m) => m.group(1)!),
        ...RegExp(r'"([^"\\]*)"').allMatches(code).map((m) => m.group(1)!),
      ].where((literal) => literal.trim().isNotEmpty).toList();
      expect(literals, isNotEmpty);
      for (final literal in literals) {
        expect(
          literal.contains(' '),
          isFalse,
          reason: 'the socket client authors no copy, and "$literal" reads as some',
        );
      }
    });

    test('states connection facts without asking anything of anyone', () async {
      final boundary = _RecordingBoundary(failingAttempts: const {2});
      final delays = _RecordedDelays();
      final controller = _controller(
        boundary: boundary,
        delays: delays,
        backoff: (attempt) => Duration(milliseconds: attempt),
      );
      final phases = <LiveConversationSocketPhase>[];
      final reasons = <String?>[];
      controller.addListener((state) {
        phases.add(state.phase);
        reasons.add(state.reasonCode);
      });

      await controller.open();
      await boundary.links.single.drop();
      await _settle();

      expect(phases, contains(LiveConversationSocketPhase.reconnecting));
      for (final reason in reasons.whereType<String>()) {
        expect(reason.startsWith('live_conversation_socket.'), isTrue);
        expect(reason.contains(' '), isFalse);
      }

      await controller.disposeSocket();
    });
  });

  group('what this slice does not touch', () {
    test('the provider reconnect path and its taxonomy are untouched', () {
      final providerSources = <String>[
        'lib/features/classrooms/application/'
            'live_classroom_reconnect_session_controller.dart',
        'lib/features/classrooms/application/'
            'live_classroom_failure_recovery_controller.dart',
        'lib/features/classrooms/presentation/'
            'live_classroom_connection_feedback.dart',
      ].map((path) => File(path).readAsStringSync()).toList();

      for (final source in providerSources) {
        expect(source.contains('live_conversation_socket'), isFalse);
        expect(source.contains('LiveConversationSocket'), isFalse);
        expect(source.contains('gathering_conversation'), isFalse);
        expect(source.contains('after_message_sequence'), isFalse);
      }

      final controllerCode = File(
        'lib/features/classrooms/application/'
        'live_conversation_socket_controller.dart',
      )
          .readAsStringSync()
          .split('\n')
          .where((line) => !line.trimLeft().startsWith('//'))
          .join('\n');
      expect(
        controllerCode.contains('live_classroom_reconnect_session_controller'),
        isFalse,
      );
      expect(
        controllerCode.contains('live_classroom_failure_recovery_controller'),
        isFalse,
      );
      expect(controllerCode.contains('livekit'), isFalse);
      expect(controllerCode.contains('LiveKit'), isFalse);
    });

    test('no freshness constant, poll, or timer is set', () {
      final controllerSource = File(
        'lib/features/classrooms/application/'
        'live_conversation_socket_controller.dart',
      ).readAsStringSync();
      final code = controllerSource
          .split('\n')
          .where((line) => !line.trimLeft().startsWith('//'))
          .join('\n');

      for (final forbidden in <String>[
        'Timer(',
        'Timer.periodic',
        'Stream.periodic',
        'refreshInterval',
        'pollInterval',
        'staleAfter',
        'freshnessTarget',
        'maxLag',
      ]) {
        expect(
          code.contains(forbidden),
          isFalse,
          reason: 'the socket client must not carry "$forbidden"',
        );
      }

      expect(liveConversationDefaultReconnectBackoff(1), const Duration(seconds: 2));
      expect(liveConversationDefaultReconnectBackoff(4), const Duration(seconds: 8));
      expect(liveConversationDefaultReconnectBackoff(99), const Duration(seconds: 30));
      expect(liveConversationDefaultMaxReconnectAttempts, greaterThan(0));
    });

    test('the client orders, fills and repairs nothing itself', () {
      final controllerSource = File(
        'lib/features/classrooms/application/'
        'live_conversation_socket_controller.dart',
      ).readAsStringSync();
      final code = controllerSource
          .split('\n')
          .where((line) => !line.trimLeft().startsWith('//'))
          .join('\n');

      for (final forbidden in <String>[
        'fetch',
        'reload(',
        'requestMessages',
        'resend',
        'deliveredMessages.sort',
        'deliveredMessages.remove',
        'removeWhere',
        'clear()',
      ]) {
        expect(
          code.contains(forbidden),
          isFalse,
          reason: 'the socket client must not carry "$forbidden"',
        );
      }

      expect(
        code.contains('deliveredMessages: mergeLiveConversationDeliveredMessage('),
        isTrue,
      );
      expect(RegExp(r'sort\(\)').allMatches(code).length, 1);
    });
  });
}
