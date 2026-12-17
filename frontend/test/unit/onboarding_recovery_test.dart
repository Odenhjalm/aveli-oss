import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/onboarding/data/onboarding_diagnostics.dart';
import 'package:aveli/features/onboarding/data/profile_notice.dart';
import 'package:aveli/core/errors/app_failure.dart';

void main() {
  const payload = {
    'notice_text_version': 'fixture',
    'title': 'Title',
    'body': 'Body',
  };

  test(
    'transient notice read retries once and renders real delivered identity',
    () async {
      var reads = 0;
      final notice = await loadProfileNotice(
        fetch: () async {
          if (++reads == 1) throw TimeoutException('synthetic');
          return payload;
        },
        retryDelay: () async {},
      );
      expect(reads, 2);
      expect(notice.textVersion, 'fixture');
    },
  );

  test(
    'failed retry terminates; malformed presentation never retried',
    () async {
      var reads = 0;
      await expectLater(
        loadProfileNotice(
          fetch: () async {
            reads++;
            throw TimeoutException('synthetic');
          },
          retryDelay: () async {},
        ),
        throwsA(isA<TimeoutException>()),
      );
      expect(reads, 2);
      reads = 0;
      await expectLater(
        loadProfileNotice(
          fetch: () async {
            reads++;
            return {};
          },
          retryDelay: () async {},
        ),
        throwsFormatException,
      );
      expect(reads, 1);
    },
  );

  test('leaving page cancels notice retry', () async {
    var reads = 0;
    var cancelled = false;
    await expectLater(
      loadProfileNotice(
        fetch: () async {
          reads++;
          throw TimeoutException('synthetic');
        },
        cancelled: () => cancelled,
        retryDelay: () async {
          cancelled = true;
        },
      ),
      throwsA(isA<TimeoutException>()),
    );
    expect(reads, 1);
  });

  test(
    'diagnostics distinguish attempts, bound count and tolerate failed delivery',
    () async {
      final events = <Map<String, dynamic>>[];
      final observer = OnboardingDiagnostics((event) async {
        events.add(event);
        throw StateError('synthetic transport failure');
      }, OnboardingStage.profile);
      observer.record(OnboardingEvent.viewed);
      observer.record(OnboardingEvent.submitStarted);
      observer.record(
        OnboardingEvent.submitFailed,
        failure: AppFailureKind.timeout,
      );
      observer.record(OnboardingEvent.submitSucceeded);
      for (var i = 0; i < 120; i++) {
        observer.record(OnboardingEvent.viewLeft);
      }
      await Future<void>.delayed(Duration.zero);
      expect(events, hasLength(100));
      expect(events.map((e) => e['attempt_id']).toSet(), hasLength(1));
      expect(events.take(4).map((e) => e['event']), [
        'viewed',
        'submit_started',
        'submit_failed',
        'submit_succeeded',
      ]);
      expect(events[2]['failure'], 'timeout');
      expect(events.last['sequence'], 100);
      expect(events[0].keys.toSet(), {
        'attempt_id',
        'stage',
        'event',
        'sequence',
        'elapsed_ms',
      });
    },
  );
}
