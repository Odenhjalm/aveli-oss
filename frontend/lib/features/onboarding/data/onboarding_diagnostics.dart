import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/errors/app_failure.dart';

enum OnboardingStage { membership, profile }

enum OnboardingEvent {
  viewed,
  noticeLoading,
  noticeReady,
  noticeFailed,
  noticeRetry,
  submitStarted,
  submitSucceeded,
  submitFailed,
  viewLeft,
}

typedef OnboardingDiagnosticSender =
    Future<void> Function(Map<String, dynamic>);

final onboardingDiagnosticSenderProvider = Provider<OnboardingDiagnosticSender>(
  (ref) {
    return (body) async {
      final client = ref.read(apiClientProvider);
      await client
          .post<Object?>(
            '/auth/onboarding/diagnostics',
            body: body,
            extra: {'onboardingDiagnostic': true},
          )
          .timeout(const Duration(seconds: 5));
    };
  },
);

class OnboardingDiagnostics {
  OnboardingDiagnostics(this._send, this.stage);
  final OnboardingDiagnosticSender _send;
  final OnboardingStage stage;
  final String attemptId = const Uuid().v4();
  final Stopwatch _clock = Stopwatch()..start();
  int _sequence = 0;

  void record(OnboardingEvent event, {AppFailureKind? failure}) {
    if (_sequence >= 100) return;
    final eventName = event.name.replaceAllMapped(
      RegExp('[A-Z]'),
      (match) => '_${match[0]!.toLowerCase()}',
    );
    final body = <String, dynamic>{
      'attempt_id': attemptId,
      'stage': stage.name,
      'event': eventName,
      'sequence': ++_sequence,
      'elapsed_ms': _clock.elapsedMilliseconds.clamp(0, 86400000),
      if (failure != null) 'failure': failure.name,
    };
    unawaited(_deliver(body));
  }

  Future<void> _deliver(Map<String, dynamic> body) async {
    try {
      await _send(body);
    } catch (_) {
    }
  }
}
