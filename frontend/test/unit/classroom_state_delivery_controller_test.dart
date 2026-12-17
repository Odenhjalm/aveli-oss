import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/features/classrooms/application/classroom_state_delivery_controller.dart';
import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';

void main() {
  const scheduled = ClassroomLiveStateProjection(
    state: 'scheduled',
    visibility: 'visible',
    reasonCode: 'scheduled',
    gatheringId: 'gathering-1',
    startsAt: null,
    endsAt: null,
    allowedActions: <String>[],
  );
  const live = ClassroomLiveStateProjection(
    state: 'live',
    visibility: 'visible',
    reasonCode: 'live_active',
    gatheringId: 'gathering-1',
    startsAt: null,
    endsAt: null,
    allowedActions: <String>['join'],
  );

  test('projection signature is deterministic and UI-relevant', () {
    final first = classroomStateDeliverySignature(
      state: 'live',
      gatheringId: 'gathering-1',
      allowedActions: const <String>['leave', 'join'],
    );
    final second = classroomStateDeliverySignature(
      state: 'live',
      gatheringId: 'gathering-1',
      allowedActions: const <String>['join', 'leave'],
    );

    expect(first, second);
    expect(scheduled.deliverySignature, isNot(live.deliverySignature));
  });

  test(
    'changed signature reconciles once and duplicates do not invalidate',
    () async {
      var projection = scheduled;
      var reconciliations = 0;
      final harness = _ControllerHarness(
        fetch: () async => projection,
        reconcile: () async {
          reconciliations += 1;
          return projection.deliverySignature;
        },
      );
      final controller = harness.controller;

      harness.activate(scheduled.deliverySignature);
      await controller.checkNow();
      expect(reconciliations, 0);

      projection = live;
      await controller.checkNow();
      expect(reconciliations, 1);

      await controller.checkNow();
      expect(reconciliations, 1);
      controller.dispose();
    },
  );

  test('simultaneous triggers collapse to exactly one in-flight GET', () async {
    final response = Completer<ClassroomLiveStateProjection>();
    var fetches = 0;
    final harness = _ControllerHarness(
      fetch: () {
        fetches += 1;
        return response.future;
      },
      reconcile: () async => scheduled.deliverySignature,
    );
    final controller = harness.controller;

    harness.activate(scheduled.deliverySignature);
    final first = controller.checkNow();
    final second = controller.reconcileAfterTransportReconnect();
    controller.setForeground(true);

    expect(fetches, 1);
    response.complete(scheduled);
    await Future.wait(<Future<void>>[first, second]);
    expect(fetches, 1);
    controller.dispose();
  });

  test('foreground, network, route, and disposal own scheduling', () async {
    var fetches = 0;
    final harness = _ControllerHarness(
      fetch: () async {
        fetches += 1;
        return scheduled;
      },
      reconcile: () async => scheduled.deliverySignature,
    );
    final controller = harness.controller;

    harness.activate(scheduled.deliverySignature);
    await _flush();
    expect(fetches, 1);

    controller.setForeground(false);
    harness.elapse(const Duration(minutes: 1));
    await _flush();
    expect(fetches, 1);

    controller.setForeground(true);
    await _flush();
    expect(fetches, 2);

    controller.setNetworkEligible(false);
    harness.elapse(const Duration(minutes: 1));
    await _flush();
    expect(fetches, 2);

    controller.setNetworkEligible(true);
    await _flush();
    expect(fetches, 3);

    controller.setRouteActive(false);
    harness.elapse(const Duration(minutes: 1));
    await _flush();
    expect(fetches, 3);

    controller.setRouteActive(true);
    await _flush();
    expect(fetches, 4);

    controller.dispose();
    harness.elapse(const Duration(minutes: 1));
    await _flush();
    expect(fetches, 4);
    expect(harness.pendingTaskCount, 0);
  });

  test(
    'bounded backoff expires freshness without changing canonical state',
    () async {
      final harness = _ControllerHarness(
        fetch: () async => throw StateError('offline'),
        reconcile: () async => scheduled.deliverySignature,
        policy: ClassroomStateDeliveryPolicy(
          pollInterval: const Duration(seconds: 5),
          retryBaseDelay: const Duration(seconds: 1),
          maxRetryDelay: const Duration(seconds: 4),
          freshnessTimeout: const Duration(milliseconds: 2500),
        ),
      );
      final controller = harness.controller;

      harness.activate(scheduled.deliverySignature);
      await _flush();
      expect(controller.state.phase, ClassroomStateDeliveryPhase.retrying);
      expect(harness.nextDelay, const Duration(seconds: 1));

      harness.elapse(const Duration(seconds: 1));
      await _flush();
      expect(harness.nextDelay, const Duration(seconds: 2));

      harness.elapse(const Duration(seconds: 2));
      await _flush();
      expect(controller.state.phase, ClassroomStateDeliveryPhase.expired);
      expect(harness.nextDelay, const Duration(seconds: 4));
      controller.dispose();
    },
  );

  test('access denial pauses until authoritative auth recovery', () async {
    var denied = true;
    var fetches = 0;
    final harness = _ControllerHarness(
      fetch: () async {
        fetches += 1;
        if (denied) {
          throw const ClassroomStateDeliveryAccessDenied(statusCode: 403);
        }
        return scheduled;
      },
      reconcile: () async {
        if (denied) {
          throw const ClassroomStateDeliveryAccessDenied(statusCode: 403);
        }
        return scheduled.deliverySignature;
      },
    );
    final controller = harness.controller;

    harness.activate(scheduled.deliverySignature);
    await _flush();
    expect(controller.state.phase, ClassroomStateDeliveryPhase.accessDenied);
    expect(harness.pendingTaskCount, 0);

    harness.elapse(const Duration(minutes: 1));
    await _flush();
    expect(fetches, 1);

    denied = false;
    controller.setAuthenticated(false);
    controller.setAuthenticated(true, recovered: true);
    await _flush();
    expect(fetches, 2);
    expect(controller.state.phase, ClassroomStateDeliveryPhase.fresh);
    controller.dispose();
  });

  for (final statusCode in [401, 403, 404]) {
    test('canonical success after detector $statusCode keeps waiting learner '
        'updated without auth or lifecycle changes', () async {
      var fetches = 0;
      var reconciliations = 0;
      final harness = _ControllerHarness(
        fetch: () async {
          fetches += 1;
          if (fetches == 1) {
            throw ClassroomStateDeliveryAccessDenied(statusCode: statusCode);
          }
          return live;
        },
        reconcile: () async {
          reconciliations += 1;
          return reconciliations == 1
              ? scheduled.deliverySignature
              : live.deliverySignature;
        },
      );
      final controller = harness.controller;
      harness.activate(scheduled.deliverySignature);
      await _flush();

      expect(controller.isEligible, isTrue);
      expect(harness.nextDelay, const Duration(seconds: 5));
      expect(harness.pendingTaskCount, 1);
      harness.elapse(const Duration(seconds: 5));
      await _flush();
      expect(fetches, 2);
      expect(reconciliations, 2);
      expect(controller.state.phase, ClassroomStateDeliveryPhase.fresh);
      expect(controller.state.failureCount, 0);
      expect(harness.pendingTaskCount, 1);
      controller.dispose();
    });
  }

  test('repeated detector denial with canonical success backs off without '
      'an immediate request loop', () async {
    var fetches = 0;
    final harness = _ControllerHarness(
      fetch: () async {
        fetches += 1;
        throw const ClassroomStateDeliveryAccessDenied(statusCode: 401);
      },
      reconcile: () async => scheduled.deliverySignature,
    );
    harness.activate(scheduled.deliverySignature);
    await _flush();

    for (final delay in [5, 5, 5, 8, 8]) {
      expect(harness.nextDelay, Duration(seconds: delay));
      expect(harness.pendingTaskCount, 1);
      final previousFetches = fetches;
      harness.elapse(Duration(seconds: delay - 1));
      await _flush();
      expect(fetches, previousFetches);
      harness.elapse(const Duration(seconds: 1));
      await _flush();
      expect(fetches, previousFetches + 1);
    }
    harness.controller.dispose();
  });

  for (final timeout in [true, false]) {
    final request = RequestOptions(path: '/classrooms/classroom-1/entry-view');
    final error = DioException(
      requestOptions: request,
      type: timeout
          ? DioExceptionType.receiveTimeout
          : DioExceptionType.badResponse,
      response: timeout
          ? null
          : Response<void>(requestOptions: request, statusCode: 503),
    );
    test(
      'canonical ${timeout ? 'timeout' : '503'} after detector denial retries '
      'authority before resuming the detector',
      () async {
        var fetches = 0;
        var canonicalReads = 0;
        final harness = _ControllerHarness(
          fetch: () async {
            if (++fetches == 1) {
              throw const ClassroomStateDeliveryAccessDenied(statusCode: 401);
            }
            return live;
          },
          reconcile: () async {
            if (++canonicalReads <= 2) throw error;
            return live.deliverySignature;
          },
        );
        harness.activate(scheduled.deliverySignature);
        await _flush();
        expect(harness.controller.isEligible, isFalse);
        expect(
          harness.controller.state.phase,
          ClassroomStateDeliveryPhase.retrying,
        );
        expect(harness.nextDelay, const Duration(seconds: 1));

        harness.elapse(const Duration(seconds: 1));
        await _flush();
        expect(canonicalReads, 2);
        expect(
          fetches,
          1,
          reason: 'only canonical authority may reopen delivery',
        );
        expect(harness.nextDelay, const Duration(seconds: 2));
        harness.elapse(const Duration(seconds: 2));
        await _flush();

        expect(canonicalReads, 3);
        expect(fetches, 2);
        expect(harness.controller.isEligible, isTrue);
        expect(
          harness.controller.state.phase,
          ClassroomStateDeliveryPhase.fresh,
        );
        expect(harness.pendingTaskCount, 1);
        harness.controller.dispose();
      },
    );

    test(
      'canonical ${timeout ? 'timeout' : '503'} during auth recovery retries '
      'without another auth event',
      () async {
        var fetches = 0;
        var canonicalReads = 0;
        final harness = _ControllerHarness(
          fetch: () async {
            if (++fetches == 1) {
              throw const ClassroomStateDeliveryAccessDenied(statusCode: 401);
            }
            return live;
          },
          reconcile: () async {
            canonicalReads += 1;
            if (canonicalReads == 1) {
              throw const ClassroomStateDeliveryAccessDenied(statusCode: 401);
            }
            if (canonicalReads == 2) throw error;
            return live.deliverySignature;
          },
        );
        harness.activate(scheduled.deliverySignature);
        await _flush();
        expect(harness.pendingTaskCount, 0);
        harness.controller.setAuthenticated(true, recovered: true);
        await _flush();
        expect(harness.controller.isEligible, isFalse);
        expect(harness.pendingTaskCount, 1);
        expect(fetches, 1);
        harness.elapse(harness.nextDelay!);
        await _flush();

        expect(canonicalReads, 3);
        expect(fetches, 2);
        expect(
          harness.controller.state.phase,
          ClassroomStateDeliveryPhase.fresh,
        );
        harness.controller.dispose();
      },
    );
  }

  test(
    'canonical 401 from temporary auth recovery retries authority automatically',
    () async {
      final calls = <String>[];
      var canonicalAvailable = false;
      final harness = _ControllerHarness(
        fetch: () async {
          calls.add('detector');
          if (!canonicalAvailable) {
            throw const ClassroomStateDeliveryAccessDenied(statusCode: 401);
          }
          return live;
        },
        reconcile: () async {
          if (!canonicalAvailable) {
            calls.add('canonical-auth-recovery-unavailable');
            final request = RequestOptions(
              path: '/classrooms/classroom-1/entry-view',
              extra: {kApiAuthRecoveryRetryableExtraKey: true},
            );
            throw DioException(
              requestOptions: request,
              type: DioExceptionType.badResponse,
              response: Response<void>(
                requestOptions: request,
                statusCode: 401,
              ),
            );
          }
          calls.add('canonical-success');
          return live.deliverySignature;
        },
      );
      harness.activate(scheduled.deliverySignature);
      await _flush();
      expect(harness.controller.isEligible, isFalse);
      expect(
        harness.controller.state.phase,
        ClassroomStateDeliveryPhase.retrying,
      );
      expect(harness.nextDelay, const Duration(seconds: 1));

      canonicalAvailable = true;
      harness.elapse(const Duration(seconds: 1));
      await _flush();
      expect(calls, [
        'detector',
        'canonical-auth-recovery-unavailable',
        'canonical-success',
        'detector',
      ]);
      expect(harness.controller.isEligible, isTrue);
      expect(harness.controller.state.phase, ClassroomStateDeliveryPhase.fresh);
      expect(harness.pendingTaskCount, 1);
      harness.controller.dispose();
    },
  );

  for (final statusCode in [401, 403, 404]) {
    test(
      'raw canonical HTTP $statusCode stays denied through network recovery',
      () async {
        var fetches = 0;
        var canonicalReads = 0;
        final harness = _ControllerHarness(
          fetch: () async {
            fetches += 1;
            throw const ClassroomStateDeliveryAccessDenied(statusCode: 401);
          },
          reconcile: () async {
            canonicalReads += 1;
            final request = RequestOptions(
              path: '/classrooms/classroom-1/entry-view',
            );
            throw DioException(
              requestOptions: request,
              type: DioExceptionType.badResponse,
              response: Response<void>(
                requestOptions: request,
                statusCode: statusCode,
              ),
            );
          },
        );
        harness.activate(scheduled.deliverySignature);
        await _flush();
        harness.controller.setNetworkEligible(false);
        harness.controller.setNetworkEligible(true);
        harness.elapse(const Duration(minutes: 1));
        await _flush();

        expect(fetches, 1);
        expect(canonicalReads, 1);
        expect(harness.controller.isEligible, isFalse);
        expect(
          harness.controller.state.phase,
          ClassroomStateDeliveryPhase.accessDenied,
        );
        expect(harness.pendingTaskCount, 0);
        harness.controller.dispose();
      },
    );
  }

  test(
    'pending canonical retry pauses offline and recovers before detector',
    () async {
      var fetches = 0;
      var canonicalReads = 0;
      final harness = _ControllerHarness(
        fetch: () async {
          if (++fetches == 1) {
            throw const ClassroomStateDeliveryAccessDenied(statusCode: 401);
          }
          return live;
        },
        reconcile: () async {
          if (++canonicalReads == 1) {
            throw StateError('temporary network outage');
          }
          return live.deliverySignature;
        },
      );
      harness.activate(scheduled.deliverySignature);
      await _flush();
      harness.controller.setNetworkEligible(false);
      harness.elapse(const Duration(minutes: 1));
      await _flush();
      expect(harness.pendingTaskCount, 0);
      expect(canonicalReads, 1);
      expect(fetches, 1);

      harness.controller.setNetworkEligible(true);
      await _flush();
      expect(canonicalReads, 2);
      expect(fetches, 2);
      expect(harness.controller.state.phase, ClassroomStateDeliveryPhase.fresh);
      harness.controller.dispose();
    },
  );

  test(
    'failed canonical recomposition retries authority before the detector',
    () async {
      final calls = <String>[];
      var canonicalReads = 0;
      final harness = _ControllerHarness(
        fetch: () async {
          calls.add('detector');
          return live;
        },
        reconcile: () async {
          canonicalReads += 1;
          if (canonicalReads == 1) {
            calls.add('canonical-unavailable');
            final request = RequestOptions(
              path: '/classrooms/classroom-1/entry-view',
            );
            throw DioException(
              requestOptions: request,
              type: DioExceptionType.badResponse,
              response: Response<void>(
                requestOptions: request,
                statusCode: 503,
              ),
            );
          }
          calls.add('canonical-success');
          return live.deliverySignature;
        },
      );
      harness.activate(scheduled.deliverySignature);
      await _flush();
      expect(harness.controller.isEligible, isFalse);
      expect(calls, ['detector', 'canonical-unavailable']);
      harness.elapse(harness.nextDelay!);
      await _flush();
      expect(calls, [
        'detector',
        'canonical-unavailable',
        'canonical-success',
        'detector',
      ]);
      expect(harness.controller.state.phase, ClassroomStateDeliveryPhase.fresh);
      expect(harness.pendingTaskCount, 1);
      harness.controller.dispose();
    },
  );

  for (final recoveryFirst in [true, false]) {
    test(
      'overlapping auth recovery restarts polling when '
      '${recoveryFirst ? 'recovery' : 'the older denied read'} finishes first',
      () async {
        final deniedReread = Completer<String>();
        final recoveryReread = Completer<String>();
        var fetches = 0;
        var reconciliations = 0;
        final harness = _ControllerHarness(
          fetch: () async {
            fetches += 1;
            if (fetches == 1) {
              throw const ClassroomStateDeliveryAccessDenied(statusCode: 401);
            }
            return live;
          },
          reconcile: () {
            reconciliations += 1;
            return reconciliations == 1
                ? deniedReread.future
                : recoveryReread.future;
          },
        );
        final controller = harness.controller;
        harness.activate(scheduled.deliverySignature);
        await _flush();
        controller.setAuthenticated(true, recovered: true);
        await _flush();
        expect(reconciliations, 2);

        if (recoveryFirst) {
          recoveryReread.complete(live.deliverySignature);
          await _flush();
          expect(
            fetches,
            1,
            reason: 'the older tick still owns the single flight',
          );
          deniedReread.completeError(
            const ClassroomStateDeliveryAccessDenied(statusCode: 401),
          );
          await _flush();
          expect(harness.pendingTaskCount, 1);
          harness.elapse(const Duration(seconds: 5));
        } else {
          deniedReread.completeError(
            const ClassroomStateDeliveryAccessDenied(statusCode: 401),
          );
          await _flush();
          expect(harness.pendingTaskCount, 0);
          recoveryReread.complete(live.deliverySignature);
        }
        await _flush();
        expect(fetches, 2);
        expect(
          reconciliations,
          2,
          reason:
              'the obsolete read must not overwrite the recovered signature',
        );
        expect(controller.isEligible, isTrue);
        expect(controller.state.phase, ClassroomStateDeliveryPhase.fresh);
        expect(harness.pendingTaskCount, 1);
        controller.dispose();
      },
    );
  }

  test(
    'an older canonical success cannot reopen a denied auth recovery',
    () async {
      final deniedReread = Completer<String>();
      final recoveryReread = Completer<String>();
      var reconciliations = 0;
      final harness = _ControllerHarness(
        fetch: () async =>
            throw const ClassroomStateDeliveryAccessDenied(statusCode: 401),
        reconcile: () => ++reconciliations == 1
            ? deniedReread.future
            : recoveryReread.future,
      );
      harness.activate(scheduled.deliverySignature);
      await _flush();
      harness.controller.setAuthenticated(true, recovered: true);
      recoveryReread.completeError(
        const ClassroomStateDeliveryAccessDenied(statusCode: 403),
      );
      await _flush();
      deniedReread.complete(scheduled.deliverySignature);
      await _flush();

      expect(harness.controller.isEligible, isFalse);
      expect(
        harness.controller.state.phase,
        ClassroomStateDeliveryPhase.accessDenied,
      );
      expect(harness.pendingTaskCount, 0);
      harness.controller.dispose();
    },
  );

  test('canonical recovery finishing offline waits for connectivity', () async {
    final reread = Completer<String>();
    var fetches = 0;
    final harness = _ControllerHarness(
      fetch: () async {
        if (++fetches == 1) {
          throw const ClassroomStateDeliveryAccessDenied(statusCode: 401);
        }
        return scheduled;
      },
      reconcile: () => reread.future,
    );
    harness.activate(scheduled.deliverySignature);
    await _flush();
    harness.controller.setNetworkEligible(false);
    reread.complete(scheduled.deliverySignature);
    await _flush();
    expect(harness.pendingTaskCount, 0);
    harness.elapse(const Duration(minutes: 1));
    expect(fetches, 1);
    harness.controller.setNetworkEligible(true);
    await _flush();
    expect(fetches, 2);
    expect(harness.pendingTaskCount, 1);
    harness.controller.dispose();
  });

  test('disposing during canonical recovery never revives polling', () async {
    final reread = Completer<String>();
    final harness = _ControllerHarness(
      fetch: () async =>
          throw const ClassroomStateDeliveryAccessDenied(statusCode: 401),
      reconcile: () => reread.future,
    );
    harness.activate(scheduled.deliverySignature);
    await _flush();
    harness.controller.dispose();
    reread.complete(scheduled.deliverySignature);
    await _flush();
    expect(harness.pendingTaskCount, 0);
  });

  test(
    'cadence is measured from tick start, so the period is the interval',
    () async {
      final harness = _ControllerHarness(
        fetch: () async {
          _ControllerHarness.advanceClock(const Duration(seconds: 2));
          return scheduled;
        },
        reconcile: () async => scheduled.deliverySignature,
      );
      final controller = harness.controller;

      harness.activate(scheduled.deliverySignature);
      await controller.checkNow();
      await _flush();

      expect(harness.nextDelay, const Duration(seconds: 3));
      controller.dispose();
    },
  );

  test('measured rest period across request durations', () async {
    const cases = <(Duration, Duration)>[
      (Duration(milliseconds: 500), Duration(seconds: 5)),
      (
        Duration(milliseconds: 1200),
        Duration(seconds: 5),
      ), // measured /live-state
      (Duration(milliseconds: 4900), Duration(milliseconds: 5900)),
      (Duration(seconds: 5), Duration(seconds: 6)),
      (Duration(seconds: 9), Duration(seconds: 10)),
      (Duration(seconds: 10), Duration(seconds: 11)), // client receive timeout
    ];

    for (final entry in cases) {
      final requestDuration = entry.$1;
      final harness = _ControllerHarness(
        fetch: () async {
          _ControllerHarness.advanceClock(requestDuration);
          return scheduled;
        },
        reconcile: () async => scheduled.deliverySignature,
      );
      final controller = harness.controller;
      harness.activate(scheduled.deliverySignature);
      await controller.checkNow();
      await _flush();

      final period = harness.nextDelay! + requestDuration;
      final expected = entry.$2;
      expect(
        period,
        expected,
        reason: 'request of $requestDuration should give a period of $expected',
      );
      controller.dispose();
    }
  });

  test(
    'a tick slower than the interval never overlaps and never re-fires instantly',
    () async {
      var fetches = 0;
      var concurrent = 0;
      var maxConcurrent = 0;
      final harness = _ControllerHarness(
        fetch: () async {
          fetches += 1;
          concurrent += 1;
          maxConcurrent = concurrent > maxConcurrent
              ? concurrent
              : maxConcurrent;
          _ControllerHarness.advanceClock(const Duration(seconds: 9));
          concurrent -= 1;
          return scheduled;
        },
        reconcile: () async => scheduled.deliverySignature,
      );
      final controller = harness.controller;

      harness.activate(scheduled.deliverySignature);
      await controller.checkNow();
      await _flush();

      expect(harness.nextDelay, const Duration(seconds: 1));
      expect(harness.pendingTaskCount, 1);

      for (var i = 0; i < 5; i += 1) {
        harness.elapse(const Duration(seconds: 1));
        await _flush();
        expect(harness.pendingTaskCount, 1);
      }

      expect(fetches, greaterThan(1));
      expect(maxConcurrent, 1);
      controller.dispose();
    },
  );

  test('retry ceiling is short only while a learner awaits a room', () async {
    var fail = false;
    final long = _ControllerHarness(
      fetch: () async {
        if (fail) throw StateError('offline');
        return scheduled;
      },
      reconcile: () async => scheduled.deliverySignature,
      policy: ClassroomStateDeliveryPolicy(
        pollInterval: const Duration(seconds: 5),
        retryBaseDelay: const Duration(seconds: 1),
        maxRetryDelay: const Duration(seconds: 30),
        freshnessTimeout: const Duration(minutes: 5),
      ),
    );
    long.activate(scheduled.deliverySignature);
    await long.controller.checkNow();
    fail = true;
    for (var i = 0; i < 8; i += 1) {
      await long.controller.checkNow();
    }
    expect(long.nextDelay, const Duration(seconds: 30));
    long.controller.dispose();

    var failLive = false;
    final short = _ControllerHarness(
      fetch: () async {
        if (failLive) throw StateError('offline');
        return live;
      },
      reconcile: () async => live.deliverySignature,
      policy: ClassroomStateDeliveryPolicy(
        pollInterval: const Duration(seconds: 5),
        retryBaseDelay: const Duration(seconds: 1),
        maxRetryDelay: const Duration(seconds: 30),
        freshnessTimeout: const Duration(minutes: 5),
      ),
    );
    short.activate(live.deliverySignature);
    await short.controller.checkNow();
    failLive = true;
    for (var i = 0; i < 8; i += 1) {
      await short.controller.checkNow();
    }
    expect(short.nextDelay, const Duration(seconds: 10));
    short.controller.dispose();
  });

  test('with no observation yet the long ceiling applies', () async {
    final harness = _ControllerHarness(
      fetch: () async => throw StateError('offline'),
      reconcile: () async => live.deliverySignature,
      policy: ClassroomStateDeliveryPolicy(
        pollInterval: const Duration(seconds: 5),
        retryBaseDelay: const Duration(seconds: 1),
        maxRetryDelay: const Duration(seconds: 30),
        freshnessTimeout: const Duration(minutes: 5),
      ),
    );
    harness.activate(live.deliverySignature);
    for (var i = 0; i < 8; i += 1) {
      await harness.controller.checkNow();
    }
    expect(harness.nextDelay, const Duration(seconds: 30));
    harness.controller.dispose();
  });

  test(
    'a policy already capped below the short ceiling is not lengthened',
    () async {
      var fail = false;
      final harness = _ControllerHarness(
        fetch: () async {
          if (fail) throw StateError('offline');
          return live;
        },
        reconcile: () async => live.deliverySignature,
        policy: ClassroomStateDeliveryPolicy(
          pollInterval: const Duration(seconds: 5),
          retryBaseDelay: const Duration(seconds: 1),
          maxRetryDelay: const Duration(seconds: 4),
          freshnessTimeout: const Duration(minutes: 5),
        ),
      );
      harness.activate(live.deliverySignature);
      await harness.controller.checkNow();
      fail = true;
      for (var i = 0; i < 8; i += 1) {
        await harness.controller.checkNow();
      }
      expect(harness.nextDelay, const Duration(seconds: 4));
      harness.controller.dispose();
    },
  );
}

class _ControllerHarness {
  _ControllerHarness({
    required ClassroomStateDeliveryFetch fetch,
    required ClassroomStateDeliveryReconcile reconcile,
    ClassroomStateDeliveryPolicy? policy,
  }) : controller = ClassroomStateDeliveryController(
         classroomId: 'classroom-1',
         fetchLiveState: fetch,
         reconcileEntryView: reconcile,
         policy:
             policy ??
             ClassroomStateDeliveryPolicy(
               pollInterval: const Duration(seconds: 5),
               retryBaseDelay: const Duration(seconds: 1),
               maxRetryDelay: const Duration(seconds: 8),
               freshnessTimeout: const Duration(seconds: 20),
             ),
         clock: () => _clock,
         schedule: _schedule,
         observer: const _NoopObserver(),
       );

  static DateTime _clock = DateTime.utc(2026, 7, 17, 12);
  static final List<_ManualTask> _tasks = <_ManualTask>[];

  final ClassroomStateDeliveryController controller;

  void activate(String canonicalSignature) {
    _clock = DateTime.utc(2026, 7, 17, 12);
    for (final task in _tasks) {
      task.cancel();
    }
    _tasks.clear();
    controller
      ..acceptCanonicalSignature(canonicalSignature)
      ..setRouteActive(true)
      ..setForeground(true)
      ..setPageVisible(true)
      ..setAuthenticated(true)
      ..setNetworkEligible(true);
  }

  int get pendingTaskCount => _tasks.where((task) => !task.cancelled).length;

  Duration? get nextDelay {
    final active = _tasks.where((task) => !task.cancelled).toList();
    if (active.isEmpty) return null;
    active.sort((a, b) => a.due.compareTo(b.due));
    return active.first.due.difference(_clock);
  }

  static void advanceClock(Duration duration) {
    _clock = _clock.add(duration);
  }

  void elapse(Duration duration) {
    _clock = _clock.add(duration);
    final due =
        _tasks
            .where((task) => !task.cancelled && !task.due.isAfter(_clock))
            .toList()
          ..sort((a, b) => a.due.compareTo(b.due));
    for (final task in due) {
      task.cancelled = true;
      task.callback();
    }
  }

  static ClassroomStateDeliveryScheduledTask _schedule(
    Duration delay,
    void Function() callback,
  ) {
    final task = _ManualTask(due: _clock.add(delay), callback: callback);
    _tasks.add(task);
    return task;
  }
}

class _ManualTask implements ClassroomStateDeliveryScheduledTask {
  _ManualTask({required this.due, required this.callback});

  final DateTime due;
  final void Function() callback;
  bool cancelled = false;

  @override
  void cancel() => cancelled = true;
}

class _NoopObserver implements ClassroomStateDeliveryObserver {
  const _NoopObserver();

  @override
  void record({
    required String classroomId,
    required ClassroomStateDeliveryPhase phase,
    required int requestCount,
    required int failureCount,
    String? reasonCode,
    Object? error,
  }) {}
}

Future<void> _flush() => Future<void>.delayed(Duration.zero);
