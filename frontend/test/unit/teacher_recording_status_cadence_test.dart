import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/presentation/teacher_classroom_page.dart';

void main() {
  group('recording status cadence', () {
    test('keeps asking while the provider still moves the recording', () {
      for (final status in const [
        'starting',
        'recording',
        'stopping',
        'finalizing',
      ]) {
        expect(
          recordingStatusKeepsChangingForTesting(status),
          isTrue,
          reason: '$status can change without the teacher',
        );
      }
    });

    test('keeps asking about the least terminal state in the machine', () {
      expect(
        recordingStatusKeepsChangingForTesting('support_required'),
        isTrue,
      );
    });

    test('stops at every state the backend can never leave', () {
      for (final status in const ['completed', 'failed', 'cancelled']) {
        expect(
          recordingStatusKeepsChangingForTesting(status),
          isFalse,
          reason: '$status has no legal transition out of it',
        );
      }
    });

    test('stops at the surface words that wait for something else', () {
      expect(recordingStatusKeepsChangingForTesting('available'), isFalse);
      expect(recordingStatusKeepsChangingForTesting('unavailable'), isFalse);
    });

    test('an unknown status is a resting state, not an endless poll', () {
      expect(recordingStatusKeepsChangingForTesting(''), isFalse);
      expect(recordingStatusKeepsChangingForTesting('  '), isFalse);
      expect(recordingStatusKeepsChangingForTesting('something_new'), isFalse);
    });

    test('surrounding whitespace does not change the decision', () {
      expect(recordingStatusKeepsChangingForTesting(' recording '), isTrue);
      expect(recordingStatusKeepsChangingForTesting(' completed '), isFalse);
      expect(
        recordingStatusKeepsChangingForTesting(' support_required '),
        isTrue,
      );
    });
  });
}
