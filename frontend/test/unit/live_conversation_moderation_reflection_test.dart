import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_conversation_socket_controller.dart';
import 'package:aveli/features/classrooms/data/live_conversation_delivered_message.dart';
import 'package:aveli/features/classrooms/data/live_conversation_moderated_message.dart';
import 'package:aveli/features/classrooms/data/live_conversation_socket_boundary.dart';


const _classroomId = '12ad1506-7f24-59d0-a9bc-c2bb4af25d63';
const _gatheringId = '1ea176bd-8413-5307-a654-dad27cf25525';
const _teacherId = 'b331f392-8c7b-54c8-9f5e-22fe335c9cc3';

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

LiveConversationSocketController _controller(_RecordingBoundary boundary) {
  return LiveConversationSocketController(
    classroomId: _classroomId,
    boundary: boundary,
    resolveEndpoint: (afterMessageSequence) => liveConversationSocketEndpoint(
      apiBaseUrl: Uri.parse('https://api.example.test'),
      classroomId: _classroomId,
    ),
    readCredential: () async => 'access-token',
  );
}

Map<String, Object?> _projectedMessage({
  required int messageSequence,
  String? messageId,
  String? messageBody = 'Hej allihop.',
  String visibilityState = 'accepted',
}) {
  return <String, Object?>{
    'message_id': messageId ?? 'message-$messageSequence',
    'message_sequence': messageSequence,
    'author_subject_id': _teacherId,
    'author_state': 'active',
    'author_display': <String, Object?>{
      'display_name': 'Rut Lärare',
      'avatar_url': null,
    },
    'visibility_state': visibilityState,
    'message_body': messageBody,
    'created_at': '2026-08-04T12:00:00+00:00',
    'updated_at': '2026-08-04T12:00:00+00:00',
  };
}

String _deliveryFrame({required int messageSequence, String? messageId}) {
  return jsonEncode(<String, Object?>{
    'type': liveConversationDeliveryFrameType,
    'gathering_id': _gatheringId,
    'message': _projectedMessage(
      messageSequence: messageSequence,
      messageId: messageId,
    ),
  });
}

String _moderationFrame({
  required String messageId,
  required String disposition,
  Map<String, Object?>? message,
}) {
  return jsonEncode(<String, Object?>{
    'type': liveConversationModerationFrameType,
    'gathering_id': _gatheringId,
    'message_id': messageId,
    'disposition': disposition,
    'message': message,
  });
}

Future<void> _settle() => Future<void>.delayed(Duration.zero);

void main() {
  group('parseLiveConversationModerationFrame', () {
    test('reads a withdrawal, which names the message and nothing else', () {
      final moderated = parseLiveConversationModerationFrame(
        _moderationFrame(
          messageId: 'message-1',
          disposition: liveConversationModerationWithdrawn,
        ),
      );

      expect(moderated, isNotNull);
      expect(moderated!.messageId, 'message-1');
      expect(moderated.isWithdrawn, isTrue);
      expect(moderated.projected, isNull);
    });

    test('reads a projected message in the delivery frame\'s own shape', () {
      final moderated = parseLiveConversationModerationFrame(
        _moderationFrame(
          messageId: 'message-1',
          disposition: liveConversationModerationProjected,
          message: _projectedMessage(
            messageSequence: 1,
            visibilityState: 'redacted',
            messageBody: null,
          ),
        ),
      );

      expect(moderated, isNotNull);
      expect(moderated!.isWithdrawn, isFalse);
      expect(moderated.projected!.visibilityState, 'redacted');
      expect(moderated.projected!.messageBody, isNull);
      expect(moderated.projected!.messageSequence, 1);
    });

    test('reads anything it does not understand as nothing at all', () {
      expect(
        parseLiveConversationModerationFrame(
          _moderationFrame(messageId: 'message-1', disposition: 'maybe'),
        ),
        isNull,
      );
      expect(
        parseLiveConversationModerationFrame(
          _moderationFrame(
            messageId: 'message-1',
            disposition: liveConversationModerationProjected,
          ),
        ),
        isNull,
      );
      expect(
        parseLiveConversationModerationFrame(
          _moderationFrame(
            messageId: 'message-1',
            disposition: liveConversationModerationProjected,
            message: _projectedMessage(messageSequence: 2),
          ),
        ),
        isNull,
      );
      expect(
        parseLiveConversationModerationFrame(_deliveryFrame(messageSequence: 1)),
        isNull,
      );
      expect(parseLiveConversationModerationFrame('not json'), isNull);
      expect(parseLiveConversationModerationFrame(null), isNull);
    });
  });

  group('applyLiveConversationModeratedMessage', () {
    LiveConversationDeliveredMessage delivered(int sequence) {
      return parseLiveConversationDeliveryFrame(
        _deliveryFrame(messageSequence: sequence),
      )!;
    }

    test('replaces a projected message in its canonical place', () {
      final current = <LiveConversationDeliveredMessage>[
        delivered(1),
        delivered(2),
      ];
      final moderated = parseLiveConversationModerationFrame(
        _moderationFrame(
          messageId: 'message-1',
          disposition: liveConversationModerationProjected,
          message: _projectedMessage(
            messageSequence: 1,
            visibilityState: 'redacted',
            messageBody: null,
          ),
        ),
      )!;

      final applied = applyLiveConversationModeratedMessage(current, moderated);

      expect(applied.map((m) => m.messageSequence), <int>[1, 2]);
      expect(applied.first.visibilityState, 'redacted');
      expect(applied.first.messageBody, isNull);
      expect(applied.last, current.last);
    });

    test('removes a withdrawn message, and only that one', () {
      final current = <LiveConversationDeliveredMessage>[
        delivered(1),
        delivered(2),
        delivered(3),
      ];
      final moderated = parseLiveConversationModerationFrame(
        _moderationFrame(
          messageId: 'message-2',
          disposition: liveConversationModerationWithdrawn,
        ),
      )!;

      final applied = applyLiveConversationModeratedMessage(current, moderated);

      expect(applied.map((m) => m.messageSequence), <int>[1, 3]);
      expect(
        applyLiveConversationModeratedMessage(applied, moderated),
        applied,
      );
    });

    test('is idempotent for a projected message too', () {
      final current = <LiveConversationDeliveredMessage>[delivered(1)];
      final moderated = parseLiveConversationModerationFrame(
        _moderationFrame(
          messageId: 'message-1',
          disposition: liveConversationModerationProjected,
          message: _projectedMessage(
            messageSequence: 1,
            visibilityState: 'hidden',
          ),
        ),
      )!;

      final once = applyLiveConversationModeratedMessage(current, moderated);
      final twice = applyLiveConversationModeratedMessage(once, moderated);
      expect(twice, once);
      expect(once.single.visibilityState, 'hidden');
    });
  });

  group('the register reflects what the backend delivered', () {
    test('a withdrawal takes the message out of the register', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();
      final link = boundary.links.single;

      link.deliver(_deliveryFrame(messageSequence: 1));
      link.deliver(_deliveryFrame(messageSequence: 2));
      await _settle();
      expect(controller.state.deliveredMessages.length, 2);

      link.deliver(
        _moderationFrame(
          messageId: 'message-1',
          disposition: liveConversationModerationWithdrawn,
        ),
      );
      await _settle();

      expect(
        controller.state.deliveredMessages.map((m) => m.messageId),
        <String>['message-2'],
      );
      expect(controller.state.discardedInboundFrames, 0);

      await controller.disposeSocket();
    });

    test('a projected transition replaces the message in place', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();
      final link = boundary.links.single;

      link.deliver(_deliveryFrame(messageSequence: 1));
      link.deliver(_deliveryFrame(messageSequence: 2));
      await _settle();

      link.deliver(
        _moderationFrame(
          messageId: 'message-1',
          disposition: liveConversationModerationProjected,
          message: _projectedMessage(
            messageSequence: 1,
            visibilityState: 'deleted',
            messageBody: null,
          ),
        ),
      );
      await _settle();

      expect(
        controller.state.deliveredMessages.map((m) => m.messageSequence),
        <int>[1, 2],
      );
      expect(controller.state.deliveredMessages.first.visibilityState, 'deleted');
      expect(controller.state.deliveredMessages.first.messageBody, isNull);

      await controller.disposeSocket();
    });

    test('a restore delivered back puts the message in its place again', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();
      final link = boundary.links.single;

      link.deliver(_deliveryFrame(messageSequence: 1));
      link.deliver(_deliveryFrame(messageSequence: 2));
      await _settle();

      link.deliver(
        _moderationFrame(
          messageId: 'message-1',
          disposition: liveConversationModerationWithdrawn,
        ),
      );
      await _settle();
      expect(controller.state.deliveredMessages.length, 1);

      link.deliver(
        _moderationFrame(
          messageId: 'message-1',
          disposition: liveConversationModerationProjected,
          message: _projectedMessage(
            messageSequence: 1,
            visibilityState: 'restored',
          ),
        ),
      );
      await _settle();

      expect(
        controller.state.deliveredMessages.map((m) => m.messageSequence),
        <int>[1, 2],
      );
      expect(controller.state.deliveredMessages.first.visibilityState, 'restored');

      await controller.disposeSocket();
    });

    test('nothing else removes an item — a drop and a close never do', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();
      final link = boundary.links.single;

      link.deliver(_deliveryFrame(messageSequence: 1));
      await _settle();

      link.deliver(jsonEncode(<String, Object?>{'type': 'presence.update'}));
      await _settle();
      expect(controller.state.discardedInboundFrames, 1);
      expect(controller.state.deliveredMessages.length, 1);

      await controller.close();
      expect(controller.state.deliveredMessages.length, 1);

      await controller.disposeSocket();
    });

    test('a withdrawal settles no pending intent', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();
      final link = boundary.links.single;

      await controller.submitMessageIntent('Hej allihop.');
      expect(controller.state.pendingIntents.length, 1);

      link.deliver(
        _moderationFrame(
          messageId: 'message-1',
          disposition: liveConversationModerationWithdrawn,
        ),
      );
      await _settle();

      expect(controller.state.pendingIntents.length, 1);

      await controller.disposeSocket();
    });
  });

  group('the client decides no visibility', () {
    String code(String path) {
      return File(path)
          .readAsStringSync()
          .split('\n')
          .where((line) => !line.trimLeft().startsWith('//'))
          .join('\n');
    }

    test('the removal is keyed on the backend disposition, not on a state', () {
      final moderationCode = code(
        'lib/features/classrooms/data/live_conversation_moderated_message.dart',
      );

      expect(moderationCode.contains('liveConversationModerationWithdrawn'), isTrue);
      expect(
        moderationCode.contains('message.messageId != moderated.messageId'),
        isTrue,
      );
      for (final forbidden in <String>[
        'visibilityState ==',
        'visibilityState !=',
        "'hidden'",
        "'redacted'",
        "'deleted'",
        "'restored'",
        "'accepted'",
        'DateTime.now',
      ]) {
        expect(
          moderationCode.contains(forbidden),
          isFalse,
          reason: 'the moderation reflection must not carry "$forbidden"',
        );
      }
    });

    test('the delivered-message merge still has no removal path', () {
      final mergeCode = code(
        'lib/features/classrooms/data/live_conversation_delivered_message.dart',
      );
      final delivery = mergeCode.split('List<LiveConversationPendingIntent>').first;
      for (final forbidden in <String>['.remove(', '.removeWhere(', 'where((message)']) {
        expect(delivery.contains(forbidden), isFalse, reason: forbidden);
      }
      expect(
        mergeCode.contains('byMessageId[delivered.messageId] = delivered;'),
        isTrue,
      );
    });

    test('the controller applies the frame and holds no removal of its own', () {
      final controllerCode = code(
        'lib/features/classrooms/application/'
        'live_conversation_socket_controller.dart',
      );

      expect(
        controllerCode.contains('applyLiveConversationModeratedMessage('),
        isTrue,
      );
      for (final forbidden in <String>[
        'removeWhere',
        'deliveredMessages.remove',
        'clear()',
        'visibilityState ==',
      ]) {
        expect(
          controllerCode.contains(forbidden),
          isFalse,
          reason: 'the socket client must not carry "$forbidden"',
        );
      }
    });

    test('the register surface still filters nothing and renders it all', () {
      final surface = code(
        'lib/features/classrooms/presentation/live_conversation_register.dart',
      );
      for (final forbidden in <String>[
        'messages.where(',
        'deliveredMessages.where(',
        '.removeWhere(',
        'messages.skip(',
        'messages.take(',
      ]) {
        expect(surface.contains(forbidden), isFalse, reason: forbidden);
      }
      expect(surface.contains('itemCount: messages.length'), isTrue);
    });
  });
}
