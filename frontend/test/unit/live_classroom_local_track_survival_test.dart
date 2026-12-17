import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';


void main() {
  test('the room does not claim a protection the SDK cannot honour', () {
    final boundary = LiveKitRoomTransportBoundary();
    addTearDown(boundary.dispose);

    expect(boundary.roomOptionsForTest.stopLocalTrackOnUnpublish, isTrue);
    expect(liveClassroomRoomOptions.stopLocalTrackOnUnpublish, isTrue);
  });
}
