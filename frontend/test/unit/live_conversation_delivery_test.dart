import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_conversation_socket_controller.dart';
import 'package:aveli/features/classrooms/data/live_conversation_delivered_message.dart';
import 'package:aveli/features/classrooms/data/live_conversation_socket_boundary.dart';


const _classroomId = '12ad1506-7f24-59d0-a9bc-c2bb4af25d63';
const _gatheringId = '1ea176bd-8413-5307-a654-dad27cf25525';
const _teacherId = 'b331f392-8c7b-54c8-9f5e-22fe335c9cc3';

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

String _deliveryFrame({
  required int messageSequence,
  String? messageId,
  String messageBody = 'Hej allihop.',
  String visibilityState = 'accepted',
  String authorDisplayName = 'Rut Lärare',
  String? authorAvatarUrl = 'https://media.aveli.test/rut.jpg',
}) {
  return jsonEncode(<String, Object?>{
    'type': liveConversationDeliveryFrameType,
    'gathering_id': _gatheringId,
    'message': <String, Object?>{
      'message_id': messageId ?? 'message-$messageSequence',
      'message_sequence': messageSequence,
      'author_subject_id': _teacherId,
      'author_state': 'active',
      'author_display': <String, Object?>{
        'display_name': authorDisplayName,
        'avatar_url': authorAvatarUrl,
      },
      'visibility_state': visibilityState,
      'message_body': messageBody,
      'created_at': '2026-08-04T12:00:00+00:00',
      'updated_at': '2026-08-04T12:00:00+00:00',
    },
  });
}

Future<void> _settle() => Future<void>.delayed(Duration.zero);

void main() {
  group('parseLiveConversationDeliveryFrame', () {
    test('reads a delivered message out of a delivery frame', () {
      final delivered = parseLiveConversationDeliveryFrame(
        _deliveryFrame(messageSequence: 4),
      );

      expect(delivered, isNotNull);
      expect(delivered!.messageSequence, 4);
      expect(delivered.messageId, 'message-4');
      expect(delivered.authorSubjectId, _teacherId);
      expect(delivered.visibilityState, 'accepted');
      expect(delivered.messageBody, 'Hej allihop.');
      expect(delivered.authorDisplayName, 'Rut Lärare');
      expect(delivered.authorAvatarUrl, 'https://media.aveli.test/rut.jpg');
    });

    test('carries the author display the backend projected', () {
      final delivered = parseLiveConversationDeliveryFrame(
        _deliveryFrame(
          messageSequence: 1,
          authorDisplayName: 'Borttaget konto',
          authorAvatarUrl: null,
        ),
      );

      expect(delivered!.authorDisplayName, 'Borttaget konto');
      expect(delivered.authorAvatarUrl, isNull);
    });

    test('reads nothing out of a frame that names no author', () {
      for (final display in <Object?>[
        null,
        <String, Object?>{},
        <String, Object?>{'display_name': '   '},
        <String, Object?>{'display_name': 7},
        'Rut Lärare',
      ]) {
        final frame =
            jsonDecode(_deliveryFrame(messageSequence: 1))
                as Map<String, Object?>;
        (frame['message']! as Map<String, Object?>)['author_display'] = display;
        expect(
          parseLiveConversationDeliveryFrame(jsonEncode(frame)),
          isNull,
          reason: '$display',
        );
      }
    });

    test('carries the visibility the backend projected and decides none', () {
      for (final state in <String>['accepted', 'restored', 'hidden']) {
        final delivered = parseLiveConversationDeliveryFrame(
          _deliveryFrame(messageSequence: 1, visibilityState: state),
        );
        expect(delivered!.visibilityState, state);
      }
    });

    test('reads exactly the fields the backend fan-out puts on the wire', () {
      final frame =
          jsonDecode(_deliveryFrame(messageSequence: 1)) as Map<String, Object?>;

      expect(frame.keys.toSet(), <String>{'type', 'gathering_id', 'message'});
      expect((frame['message']! as Map).keys.toSet(), <String>{
        'message_id',
        'message_sequence',
        'author_subject_id',
        'author_state',
        'author_display',
        'visibility_state',
        'message_body',
        'created_at',
        'updated_at',
      });
      expect(
        ((frame['message']! as Map)['author_display']! as Map).keys.toSet(),
        <String>{'display_name', 'avatar_url'},
      );
      expect(parseLiveConversationDeliveryFrame(jsonEncode(frame)), isNotNull);
    });

    test('reads nothing out of a frame that is not a delivery', () {
      final notDeliveries = <Object?>[
        null,
        '',
        'not json at all',
        '{"message_body":"hello"}',
        jsonEncode(<String, Object?>{'type': 'something.else'}),
        jsonEncode(<String, Object?>{
          'type': liveConversationDeliveryFrameType,
          'message': <String, Object?>{'message_id': 'x'},
        }),
        jsonEncode(<String, Object?>{
          'type': liveConversationDeliveryFrameType,
          'message': <String, Object?>{
            'message_id': 'x',
            'message_sequence': 0,
            'author_state': 'active',
            'visibility_state': 'accepted',
            'created_at': '2026-08-04T12:00:00+00:00',
            'updated_at': '2026-08-04T12:00:00+00:00',
          },
        }),
        <int>[0, 1],
      ];

      for (final frame in notDeliveries) {
        expect(parseLiveConversationDeliveryFrame(frame), isNull, reason: '$frame');
      }
    });
  });

  group('mergeLiveConversationDeliveredMessage', () {
    LiveConversationDeliveredMessage message(int sequence, {String? id}) {
      return parseLiveConversationDeliveryFrame(
        _deliveryFrame(messageSequence: sequence, messageId: id),
      )!;
    }

    test('orders by message_sequence, never by arrival', () {
      var items = const <LiveConversationDeliveredMessage>[];
      for (final sequence in <int>[7, 3, 5]) {
        items = mergeLiveConversationDeliveredMessage(items, message(sequence));
      }

      expect(
        items.map((item) => item.messageSequence).toList(),
        <int>[3, 5, 7],
      );
    });

    test('a redelivered message replaces itself and never duplicates', () {
      var items = const <LiveConversationDeliveredMessage>[];
      items = mergeLiveConversationDeliveredMessage(items, message(1));
      items = mergeLiveConversationDeliveredMessage(items, message(2));
      items = mergeLiveConversationDeliveredMessage(items, message(1));

      expect(items.length, 2);
      expect(items.map((item) => item.messageSequence).toList(), <int>[1, 2]);
    });

    test('merging never removes an item', () {
      var items = const <LiveConversationDeliveredMessage>[];
      for (final sequence in <int>[1, 2, 3]) {
        items = mergeLiveConversationDeliveredMessage(items, message(sequence));
      }
      final before = items.map((item) => item.messageId).toSet();

      items = mergeLiveConversationDeliveredMessage(items, message(9));

      expect(items.map((item) => item.messageId).toSet(), containsAll(before));
      expect(items.length, 4);
    });
  });

  group('LiveConversationSocketController delivery', () {
    test('messages arrive on their own, with nothing fetched', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();

      boundary.links.single.deliver(_deliveryFrame(messageSequence: 1));
      await _settle();

      expect(controller.state.deliveredMessages.length, 1);
      expect(controller.state.deliveredMessages.single.messageSequence, 1);
      expect(controller.state.deliveredMessages.single.messageBody, 'Hej allihop.');
      expect(controller.state.discardedInboundFrames, 0);

      await controller.disposeSocket();
    });

    test('frames arriving out of order render in message_sequence order', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();

      boundary.links.single.deliver(_deliveryFrame(messageSequence: 3));
      boundary.links.single.deliver(_deliveryFrame(messageSequence: 1));
      boundary.links.single.deliver(_deliveryFrame(messageSequence: 2));
      await _settle();

      expect(
        controller.state.deliveredMessages
            .map((message) => message.messageSequence)
            .toList(),
        <int>[1, 2, 3],
      );

      await controller.disposeSocket();
    });

    test('a redelivered frame duplicates nothing and reorders nothing', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();

      boundary.links.single.deliver(_deliveryFrame(messageSequence: 1));
      boundary.links.single.deliver(_deliveryFrame(messageSequence: 2));
      boundary.links.single.deliver(_deliveryFrame(messageSequence: 1));
      boundary.links.single.deliver(_deliveryFrame(messageSequence: 2));
      await _settle();

      expect(
        controller.state.deliveredMessages
            .map((message) => message.messageSequence)
            .toList(),
        <int>[1, 2],
      );

      await controller.disposeSocket();
    });

    test('a frame that is not a delivery is still interpreted as nothing', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();

      boundary.links.single.deliver('{"message_body":"hello"}');
      boundary.links.single.deliver(<int>[0, 1]);
      boundary.links.single.deliver(_deliveryFrame(messageSequence: 1));
      await _settle();

      expect(controller.state.discardedInboundFrames, 2);
      expect(controller.state.deliveredMessages.length, 1);

      await controller.disposeSocket();
    });

    test('a closed socket removes no delivered message', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();

      boundary.links.single.deliver(_deliveryFrame(messageSequence: 1));
      boundary.links.single.deliver(_deliveryFrame(messageSequence: 2));
      await _settle();

      await boundary.links.single.remoteClose(
        liveConversationSocketCloseLessonEnded,
      );
      await _settle();

      expect(controller.state.phase, LiveConversationSocketPhase.closed);
      expect(
        controller.state.deliveredMessages
            .map((message) => message.messageSequence)
            .toList(),
        <int>[1, 2],
      );
      expect(boundary.links.length, 1);

      await controller.disposeSocket();
    });

    test('a stream error removes no delivered message', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();

      boundary.links.single.deliver(_deliveryFrame(messageSequence: 1));
      await _settle();
      boundary.links.single._inbound.addError(const SocketFailure());
      await _settle();

      expect(controller.state.deliveredMessages.length, 1);
      expect(controller.state.deliveredMessages.single.messageSequence, 1);

      await controller.disposeSocket();
    });

    test('a client close removes no delivered message', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary);
      await controller.open();

      boundary.links.single.deliver(_deliveryFrame(messageSequence: 5));
      await _settle();
      await controller.close();

      expect(controller.state.deliveredMessages.single.messageSequence, 5);

      await controller.disposeSocket();
    });

    test('receiving owns no ordering, no fetch and no write', () {
      final source = File(
        'lib/features/classrooms/data/'
        'live_conversation_delivered_message.dart',
      ).readAsStringSync().split('\n').where((line) {
        final trimmed = line.trimLeft();
        return !trimmed.startsWith('//');
      }).join('\n');

      expect(source.contains('.messageSequence.compareTo('), isTrue);
      for (final forbidden in <String>[
        'DateTime.now',
        'arrivalIndex',
        'receivedAt',
        'localOrder',
        'removeWhere',
        'remove(',
        'clear()',
        'send(',
        'invalidate(',
        'http',
        'refresh',
      ]) {
        expect(
          source.contains(forbidden),
          isFalse,
          reason: 'delivered items must not carry "$forbidden"',
        );
      }
    });
  });
}

final class SocketFailure implements Exception {
  const SocketFailure();
}
