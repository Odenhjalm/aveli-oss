import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/observability/unhandled_error_reporter.dart';

final class _ThrowingToString {
  @override
  String toString() => throw StateError('toString exploded');
}

void main() {
  setUp(AveliObservability.resetForTesting);

  test('routes an uncaught error to AveliObservability with its stack', () {
    reportUnhandledError(
      source: 'zone',
      error: StateError('boom'),
      stackTrace: StackTrace.current,
    );

    final events = AveliObservability.eventsSnapshot(
      category: ObservabilityCategory.runtime,
    );
    expect(events, hasLength(1));
    final event = events.single;
    expect(event['event_name'], 'runtime.unhandled_error');
    expect(event['severity'], ObservabilitySeverity.error);
    expect(event['outcome'], 'failed');
    final data = event['data']! as Map<String, Object?>;
    expect(data['source'], 'zone');
    expect(data['failure_class'], 'state_error');
    expect(data['error'], contains('boom'));
    expect(data['stack'], contains('unhandled_error_reporter_test'));
  });

  test('reports without a stack trace', () {
    reportUnhandledError(source: 'flutter_error', error: StateError('boom'));

    final events = AveliObservability.eventsSnapshot(
      category: ObservabilityCategory.runtime,
    );
    expect(events, hasLength(1));
    final data = events.single['data']! as Map<String, Object?>;
    expect(data['source'], 'flutter_error');
    expect(data['stack'], isNull);
  });

  test('an observability failure never propagates out of the reporter', () {
    expect(
      () => reportUnhandledError(source: 'zone', error: _ThrowingToString()),
      returnsNormally,
    );
    expect(
      AveliObservability.eventsSnapshot(
        category: ObservabilityCategory.runtime,
      ),
      isEmpty,
    );
  });
}
