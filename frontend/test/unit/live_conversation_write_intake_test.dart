import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_conversation_socket_controller.dart';
import 'package:aveli/features/classrooms/data/live_conversation_delivered_message.dart';
import 'package:aveli/features/classrooms/data/live_conversation_socket_boundary.dart';


const _classroomId = '12ad1506-7f24-59d0-a9bc-c2bb4af25d63';
const _gatheringId = '1ea176bd-8413-5307-a654-dad27cf25525';
const _subjectId = 'b331f392-8c7b-54c8-9f5e-22fe335c9cc3';
const _otherSubjectId = '5fd2bdd6-e10e-5cee-8fac-3f4d43b8f9cd';

final class _FakeLink implements LiveConversationSocketLink {
  _FakeLink({this.sendError});

  final Object? sendError;
  final StreamController<Object?> _inbound = StreamController<Object?>();
  final List<String> sent = <String>[];
  int closeCalls = 0;
  int? _closeCode;

  @override
  Stream<Object?> get inbound => _inbound.stream;

  @override
  int? get closeCode => _closeCode;

  @override
  void send(String frame) {
    if (sendError != null) throw sendError!;
    sent.add(frame);
  }

  @override
  Future<void> close() async {
    closeCalls += 1;
    if (!_inbound.isClosed) await _inbound.close();
  }

  void deliver(Object? frame) => _inbound.add(frame);

  Future<void> remoteClose(int code) async {
    _closeCode = code;
    if (!_inbound.isClosed) await _inbound.close();
  }
}

final class _RecordingBoundary implements LiveConversationSocketBoundary {
  _RecordingBoundary({this.sendError});

  final Object? sendError;
  final List<_FakeLink> links = <_FakeLink>[];

  @override
  Future<LiveConversationSocketLink> connect({
    required Uri endpoint,
    required String authorization,
  }) async {
    final link = _FakeLink(sendError: sendError);
    links.add(link);
    return link;
  }
}

LiveConversationSocketController _controller(
  _RecordingBoundary boundary, {
  String? authoringSubjectId = _subjectId,
}) {
  return LiveConversationSocketController(
    classroomId: _classroomId,
    boundary: boundary,
    resolveEndpoint: (afterMessageSequence) => liveConversationSocketEndpoint(
      apiBaseUrl: Uri.parse('https://api.example.test'),
      classroomId: _classroomId,
    ),
    readCredential: () async => 'access-token',
    authoringSubjectId: authoringSubjectId,
  );
}

String _deliveryFrame({
  required int messageSequence,
  String? messageId,
  String messageBody = 'Hej allihop.',
  String authorSubjectId = _subjectId,
}) {
  return jsonEncode(<String, Object?>{
    'type': liveConversationDeliveryFrameType,
    'gathering_id': _gatheringId,
    'message': <String, Object?>{
      'message_id': messageId ?? 'message-$messageSequence',
      'message_sequence': messageSequence,
      'author_subject_id': authorSubjectId,
      'author_state': 'active',
      'author_display': <String, Object?>{
        'display_name': 'Rut Elev',
        'avatar_url': null,
      },
      'visibility_state': 'accepted',
      'message_body': messageBody,
      'created_at': '2026-08-04T12:00:00+00:00',
      'updated_at': '2026-08-04T12:00:00+00:00',
    },
  });
}

Future<void> _settle() => Future<void>.delayed(Duration.zero);

void main() {
  group('encodeLiveConversationMessageIntent', () {
    test('carries the body and proposes nothing else', () {
      final frame =
          jsonDecode(encodeLiveConversationMessageIntent('Hej allihop.'))
              as Map<String, Object?>;

      expect(frame.keys.toSet(), <String>{'type', 'message_body'});
      expect(frame['type'], 'gathering_conversation.message_intent');
      expect(frame['message_body'], 'Hej allihop.');
    });
  });

  group('submitMessageIntent', () {
    test('puts one intent on the wire and holds it as evidence', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();

      final outcome = await controller.submitMessageIntent('  Hej allihop.  ');

      expect(outcome, LiveConversationIntentSubmission.submitted);
      expect(boundary.links.single.sent, <String>[
        encodeLiveConversationMessageIntent('Hej allihop.'),
      ]);
      expect(controller.state.pendingIntents, hasLength(1));
      expect(
        controller.state.pendingIntents.single.messageBody,
        'Hej allihop.',
      );
      expect(controller.state.deliveredMessages, isEmpty);

      await controller.disposeSocket();
    });

    test('an empty body is asked of no one', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();

      expect(
        await controller.submitMessageIntent('   '),
        LiveConversationIntentSubmission.emptyBody,
      );
      expect(boundary.links.single.sent, isEmpty);
      expect(controller.state.pendingIntents, isEmpty);

      await controller.disposeSocket();
    });

    test('nothing is submitted over a socket that is not held', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);

      expect(
        await controller.submitMessageIntent('Hej'),
        LiveConversationIntentSubmission.socketNotHeld,
      );
      expect(boundary.links, isEmpty);
      expect(controller.state.pendingIntents, isEmpty);

      await controller.open();
      await controller.close();

      expect(
        await controller.submitMessageIntent('Hej igen'),
        LiveConversationIntentSubmission.socketNotHeld,
      );
      expect(boundary.links.single.sent, isEmpty);
      expect(controller.state.pendingIntents, isEmpty);

      await controller.disposeSocket();
    });

    test('an intent that did not leave is not held as evidence', () async {
      final boundary = _RecordingBoundary(sendError: StateError('gone'));
      final controller = _controller(boundary);
      await controller.open();

      expect(
        await controller.submitMessageIntent('Hej'),
        LiveConversationIntentSubmission.sendFailed,
      );
      expect(controller.state.pendingIntents, isEmpty);
      expect(boundary.links, hasLength(1));

      await controller.disposeSocket();
    });
  });

  group('optimistic evidence is settled by the accepted delivery', () {
    test('the delivered message settles the pending intent', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();
      await controller.submitMessageIntent('Hej allihop.');

      boundary.links.single.deliver(
        _deliveryFrame(messageSequence: 4, messageBody: 'Hej allihop.'),
      );
      await _settle();

      expect(controller.state.pendingIntents, isEmpty);
      expect(controller.state.deliveredMessages, hasLength(1));
      expect(controller.state.deliveredMessages.single.messageSequence, 4);
      expect(controller.state.deliveredMessages.single.messageId, 'message-4');

      await controller.disposeSocket();
    });

    test('optimistic order never becomes ordering truth', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();

      await controller.submitMessageIntent('Först');
      await controller.submitMessageIntent('Sedan');
      expect(
        controller.state.pendingIntents.map((i) => i.messageBody).toList(),
        <String>['Först', 'Sedan'],
      );

      boundary.links.single.deliver(
        _deliveryFrame(messageSequence: 9, messageBody: 'Först'),
      );
      boundary.links.single.deliver(
        _deliveryFrame(messageSequence: 8, messageBody: 'Sedan'),
      );
      await _settle();

      expect(
        controller.state.deliveredMessages
            .map((m) => m.messageSequence)
            .toList(),
        <int>[8, 9],
      );
      expect(
        controller.state.deliveredMessages.map((m) => m.messageBody).toList(),
        <String>['Sedan', 'Först'],
      );
      expect(controller.state.pendingIntents, isEmpty);

      await controller.disposeSocket();
    });

    test('a pending intent never takes a place in the register', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();

      boundary.links.single.deliver(
        _deliveryFrame(messageSequence: 2, messageBody: 'Från någon annan'),
      );
      await _settle();
      await controller.submitMessageIntent('Mitt eget');

      expect(controller.state.deliveredMessages, hasLength(1));
      expect(controller.state.pendingIntents, hasLength(1));
      expect(
        controller.state.deliveredMessages.map((m) => m.messageBody).toList(),
        <String>['Från någon annan'],
      );

      await controller.disposeSocket();
    });

    test("someone else's message settles nothing of this subject's", () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();
      await controller.submitMessageIntent('Hej allihop.');

      boundary.links.single.deliver(
        _deliveryFrame(
          messageSequence: 3,
          messageBody: 'Hej allihop.',
          authorSubjectId: _otherSubjectId,
        ),
      );
      await _settle();

      expect(controller.state.pendingIntents, hasLength(1));
      expect(controller.state.deliveredMessages, hasLength(1));

      boundary.links.single.deliver(
        _deliveryFrame(messageSequence: 4, messageBody: 'Hej allihop.'),
      );
      await _settle();

      expect(controller.state.pendingIntents, isEmpty);
      expect(controller.state.deliveredMessages, hasLength(2));

      await controller.disposeSocket();
    });

    test('a redelivery settles nothing twice and removes nothing', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();
      await controller.submitMessageIntent('Hej allihop.');
      await controller.submitMessageIntent('Hej allihop.');

      final frame = _deliveryFrame(messageSequence: 1, messageId: 'message-1');
      boundary.links.single.deliver(frame);
      boundary.links.single.deliver(frame);
      await _settle();

      expect(controller.state.deliveredMessages, hasLength(1));
      expect(controller.state.pendingIntents, hasLength(1));

      await controller.disposeSocket();
    });

    test('a closed socket removes nothing, delivered or pending', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();
      boundary.links.single.deliver(_deliveryFrame(messageSequence: 1));
      await _settle();
      await controller.submitMessageIntent('Ännu inte levererat');

      await boundary.links.single.remoteClose(
        liveConversationSocketCloseLessonEnded,
      );
      await _settle();

      expect(controller.state.phase, LiveConversationSocketPhase.closed);
      expect(controller.state.deliveredMessages, hasLength(1));
      expect(controller.state.pendingIntents, hasLength(1));
      expect(boundary.links.single.sent, hasLength(1));

      await controller.disposeSocket();
    });
  });

  group('reconcileLiveConversationPendingIntents', () {
    LiveConversationDeliveredMessage delivered({
      required int sequence,
      String body = 'Hej allihop.',
      String author = _subjectId,
    }) {
      return parseLiveConversationDeliveryFrame(
        _deliveryFrame(
          messageSequence: sequence,
          messageBody: body,
          authorSubjectId: author,
        ),
      )!;
    }

    const pending = <LiveConversationPendingIntent>[
      LiveConversationPendingIntent(localId: 'intent-1', messageBody: 'Först'),
      LiveConversationPendingIntent(localId: 'intent-2', messageBody: 'Sedan'),
    ];

    test('settles the oldest evidence for that body, and only one', () {
      final settled = reconcileLiveConversationPendingIntents(
        <LiveConversationPendingIntent>[
          ...pending,
          const LiveConversationPendingIntent(
            localId: 'intent-3',
            messageBody: 'Först',
          ),
        ],
        delivered(sequence: 1, body: 'Först'),
        authoringSubjectId: _subjectId,
      );

      expect(settled.map((intent) => intent.localId).toList(), <String>[
        'intent-2',
        'intent-3',
      ]);
    });

    test('settles nothing it cannot match', () {
      expect(
        reconcileLiveConversationPendingIntents(
          pending,
          delivered(sequence: 1, body: 'Något annat'),
          authoringSubjectId: _subjectId,
        ),
        pending,
      );
      expect(
        reconcileLiveConversationPendingIntents(
          pending,
          delivered(sequence: 1, body: 'Först', author: _otherSubjectId),
          authoringSubjectId: _subjectId,
        ),
        pending,
      );
      expect(
        reconcileLiveConversationPendingIntents(
          const <LiveConversationPendingIntent>[],
          delivered(sequence: 1, body: 'Först'),
        ),
        isEmpty,
      );
    });
  });

  group('the client boundary', () {
    test('carries one send — intent — and no media path', () {
      final boundarySource = File(
        'lib/features/classrooms/data/live_conversation_socket_boundary.dart',
      ).readAsStringSync();
      final controllerSource = File(
        'lib/features/classrooms/application/'
        'live_conversation_socket_controller.dart',
      ).readAsStringSync();
      final dataSource = File(
        'lib/features/classrooms/data/live_conversation_delivered_message.dart',
      ).readAsStringSync();
      final source = <String>[boundarySource, controllerSource, dataSource]
          .expand((text) => text.split('\n'))
          .where((line) => !line.trimLeft().startsWith('//'))
          .join('\n');

      for (final forbidden in <String>[
        'livekit',
        'LiveKit',
        'canPublish',
        'Room(',
        'acknowledg',
        'receipt',
        'Ack',
      ]) {
        expect(
          source.contains(forbidden),
          isFalse,
          reason: 'client socket must not carry "$forbidden"',
        );
      }

      expect('sink.add'.allMatches(source).length, 1);
      expect(
        source.contains('link.send(encodeLiveConversationMessageIntent(body))'),
        isTrue,
      );
      expect("'gathering_conversation.".allMatches(source).length, 2);
    });
  });
}
