import 'dart:async';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_conversation_socket_controller.dart';
import 'package:aveli/features/classrooms/data/live_conversation_socket_boundary.dart';

const _classroomId = '12ad1506-7f24-59d0-a9bc-c2bb4af25d63';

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
  _RecordingBoundary({this.error});

  final Object? error;
  final List<Uri> endpoints = <Uri>[];
  final List<String> authorizations = <String>[];
  final List<_FakeLink> links = <_FakeLink>[];

  @override
  Future<LiveConversationSocketLink> connect({
    required Uri endpoint,
    required String authorization,
  }) async {
    endpoints.add(endpoint);
    authorizations.add(authorization);
    if (error != null) throw error!;
    final link = _FakeLink();
    links.add(link);
    return link;
  }
}

LiveConversationSocketController _controller({
  required _RecordingBoundary boundary,
  String? credential = 'access-token',
}) {
  return LiveConversationSocketController(
    classroomId: _classroomId,
    boundary: boundary,
    resolveEndpoint: (afterMessageSequence) => liveConversationSocketEndpoint(
      apiBaseUrl: Uri.parse('https://api.example.test'),
      classroomId: _classroomId,
    ),
    readCredential: () async => credential,
  );
}

void main() {
  group('liveConversationSocketEndpoint', () {
    test('derives the websocket endpoint from the API base', () {
      expect(
        liveConversationSocketEndpoint(
          apiBaseUrl: Uri.parse('https://api.example.test'),
          classroomId: _classroomId,
        ).toString(),
        'wss://api.example.test/classrooms/$_classroomId/live/conversation',
      );
      expect(
        liveConversationSocketEndpoint(
          apiBaseUrl: Uri.parse('http://127.0.0.1:8000/'),
          classroomId: _classroomId,
        ).toString(),
        'ws://127.0.0.1:8000/classrooms/$_classroomId/live/conversation',
      );
    });
  });

  group('LiveConversationSocketController', () {
    test('establishes one socket carrying the credential it already had',
        () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary: boundary);

      await controller.open();

      expect(controller.state.phase, LiveConversationSocketPhase.connected);
      expect(boundary.links, hasLength(1));
      expect(boundary.authorizations, ['access-token']);
      expect(
        boundary.endpoints.single.toString(),
        'wss://api.example.test/classrooms/$_classroomId/live/conversation',
      );

      await controller.disposeSocket();
    });

    test('opening twice holds one socket, never two', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary: boundary);

      await controller.open();
      await controller.open();

      expect(boundary.links, hasLength(1));
      expect(controller.state.phase, LiveConversationSocketPhase.connected);

      await controller.disposeSocket();
    });

    test('reports a refused or failed handshake without retrying', () async {
      final boundary = _RecordingBoundary(error: StateError('refused'));
      final controller = _controller(boundary: boundary);

      await controller.open();

      expect(controller.state.phase, LiveConversationSocketPhase.failed);
      expect(
        controller.state.reasonCode,
        'live_conversation_socket.connect_failed.state_error',
      );
      expect(boundary.links, isEmpty);

      await controller.disposeSocket();
    });

    test('reports a missing credential rather than connecting', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary: boundary, credential: null);

      await controller.open();

      expect(controller.state.phase, LiveConversationSocketPhase.failed);
      expect(
        controller.state.reasonCode,
        'live_conversation_socket.no_credential',
      );
      expect(boundary.endpoints, isEmpty);

      await controller.disposeSocket();
    });

    test('discards arriving frames and surfaces none as content', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary: boundary);
      await controller.open();

      boundary.links.single.deliver('{"message_body":"hello"}');
      boundary.links.single.deliver(<int>[0, 1]);
      await Future<void>.delayed(Duration.zero);

      expect(controller.state.discardedInboundFrames, 2);
      expect(
        controller.state.props,
        everyElement(isNot(contains('message_body'))),
      );

      await controller.disposeSocket();
    });

    test('a remote close ends the socket and nothing reopens it', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary: boundary);
      await controller.open();

      await boundary.links.single.remoteClose(
        liveConversationSocketCloseLessonEnded,
      );
      await Future<void>.delayed(Duration.zero);

      expect(controller.state.phase, LiveConversationSocketPhase.closed);
      expect(
        controller.state.reasonCode,
        'live_conversation_socket.lesson_ended',
      );
      expect(controller.state.closeCode, liveConversationSocketCloseLessonEnded);
      expect(boundary.links, hasLength(1));

      await controller.disposeSocket();
    });

    test('names every backend closure honestly', () {
      expect(
        liveConversationSocketClosureReason(
          liveConversationSocketCloseEligibilityLost,
        ),
        'live_conversation_socket.eligibility_lost',
      );
      expect(
        liveConversationSocketClosureReason(
          liveConversationSocketCloseSuperseded,
        ),
        'live_conversation_socket.superseded',
      );
      expect(
        liveConversationSocketClosureReason(liveConversationSocketCloseTeardown),
        'live_conversation_socket.teardown',
      );
      expect(
        liveConversationSocketClosureReason(liveConversationSocketCloseRefused),
        'live_conversation_socket.refused',
      );
      expect(liveConversationSocketClosureReason(null), isNull);
    });

    test('closing releases the link and leaves nothing held', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary: boundary);
      await controller.open();

      await controller.close();

      expect(controller.state.phase, LiveConversationSocketPhase.closed);
      expect(controller.state.isHeld, isFalse);
      expect(boundary.links.single.closeCalls, greaterThanOrEqualTo(1));

      await controller.disposeSocket();
    });

    test('disposing tears the socket down', () async {
      final boundary = _RecordingBoundary();
      final controller = _controller(boundary: boundary);
      await controller.open();

      await controller.disposeSocket();

      expect(controller.state.phase, LiveConversationSocketPhase.disposed);
      expect(boundary.links.single.closeCalls, greaterThanOrEqualTo(1));
    });

    test('the client owns no media path', () {
      final boundarySource = File(
        'lib/features/classrooms/data/live_conversation_socket_boundary.dart',
      ).readAsStringSync();
      final controllerSource = File(
        'lib/features/classrooms/application/'
        'live_conversation_socket_controller.dart',
      ).readAsStringSync();
      final source = <String>[boundarySource, controllerSource]
          .expand((text) => text.split('\n'))
          .where((line) => !line.trimLeft().startsWith('//'))
          .join('\n');

      for (final forbidden in <String>[
        'livekit',
        'LiveKit',
        'canPublish',
        'Room(',
      ]) {
        expect(
          source.contains(forbidden),
          isFalse,
          reason: 'client socket must not carry "$forbidden"',
        );
      }

      final boundaryCode = boundarySource
          .split('\n')
          .where((line) => !line.trimLeft().startsWith('//'))
          .join('\n');
      for (final forbidden in <String>[
        'reconnect',
        'retry',
        'live_classroom_reconnect_session_controller',
        'live_classroom_failure_recovery_controller',
      ]) {
        expect(
          boundaryCode.contains(forbidden),
          isFalse,
          reason: 'the socket boundary must not carry "$forbidden"',
        );
      }
    });
  });
}
