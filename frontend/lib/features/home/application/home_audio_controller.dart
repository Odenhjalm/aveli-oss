import 'dart:async';

import 'package:dio/dio.dart';
import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/data/models/home_player_library.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/application/home_player_startup_metrics.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';

const int kHomeAudioBootQueueLimit = 12;
const int kHomeAudioFullQueueLimit = 30;

final homeAudioRepositoryProvider = Provider<HomeAudioRepository>((ref) {
  final client = ref.watch(apiClientProvider);
  return HomeAudioRepository(client);
});

class HomeAudioState extends Equatable {
  const HomeAudioState({
    required this.items,
    required this.homeplayerLogo,
    required this.textBundle,
  });

  factory HomeAudioState.fromPayload(HomeAudioFeedPayload payload) {
    return HomeAudioState(
      items: List<HomeAudioFeedItem>.unmodifiable(payload.items),
      homeplayerLogo: payload.homeplayerLogo,
      textBundle: payload.textBundle,
    );
  }

  final List<HomeAudioFeedItem> items;
  final HomePlayerLogoSet homeplayerLogo;
  final HomePlayerTextBundle textBundle;

  @override
  List<Object?> get props => [items, homeplayerLogo, textBundle];
}

class HomeAudioController extends AutoDisposeAsyncNotifier<HomeAudioState> {
  HomeAudioRepository get _repository => ref.read(homeAudioRepositoryProvider);
  bool _topUpAttempted = false;

  Future<void>? _activeRefresh;
  Future<void>? _queuedUserRefresh;

  @override
  FutureOr<HomeAudioState> build() async {
    ref.listen(
      homePlayerStartupMetricsProvider.select(
        (metrics) => metrics.shouldRenderDashboardPayloads,
      ),
      (previous, released) {
        if (released) {
          unawaited(_maybeTopUpQueue());
        }
      },
      fireImmediately: true,
    );
    final hasQueue = ref
        .read(homeAudioSessionControllerProvider)
        .queue
        .isNotEmpty;
    return _load(
      limit: hasQueue ? kHomeAudioFullQueueLimit : kHomeAudioBootQueueLimit,
    );
  }

  Future<void> _maybeTopUpQueue() async {
    if (_topUpAttempted) return;
    final session = ref.read(homeAudioSessionControllerProvider);
    if (session.queue.length != kHomeAudioBootQueueLimit) return;
    _topUpAttempted = true;
    try {
      final read = await _repository.fetchHomeAudioWithMetadata(
        limit: kHomeAudioFullQueueLimit,
      );
      final appendedCount = ref
          .read(homeAudioSessionControllerProvider.notifier)
          .appendQueueTail(read.payload.items);
      BootLog.event(
        'boot.home_audio.queue_top_up',
        {
          'status': 'complete',
          'fetched_item_count': read.payload.items.length,
          'appended_count': appendedCount,
          'queue_count': ref
              .read(homeAudioSessionControllerProvider)
              .queue
              .length,
          'backend_duration_ms': read.backendDurationMs,
        },
        phase: BootPhase.homeReady,
        owner: 'home_audio_controller',
        outcome: 'complete',
      );
    } catch (error) {
      BootLog.event(
        'boot.home_audio.queue_top_up',
        {
          'status': 'failed',
          'failure_class': AveliObservability.failureClass(error),
        },
        level: 900,
        phase: BootPhase.homeReady,
        owner: 'home_audio_controller',
        outcome: 'failed',
      );
    }
  }

  Future<HomeAudioState> _load({required int limit}) async {
    final startedAt = DateTime.now();
    BootLog.event(
      'boot.home_audio_request_start',
      {'endpoint_id': 'home_audio', 'path': '/home/audio', 'outcome': 'start'},
      phase: BootPhase.homeReady,
      owner: 'home_audio_controller',
      outcome: 'start',
    );
    try {
      final read = await _repository.fetchHomeAudioWithMetadata(limit: limit);
      final payload = read.payload;
      BootLog.event(
        'boot.home_audio_request_complete',
        {
          'endpoint_id': 'home_audio',
          'path': '/home/audio',
          'status': 'success',
          'status_class': AveliObservability.httpStatusClass(read.statusCode),
          'backend_request_id': read.backendRequestId,
          'backend_duration_ms': read.backendDurationMs,
          'client_elapsed_ms': read.dioRoundTripMs,
          'dio_round_trip_ms': read.dioRoundTripMs,
          if (read.phases != null)
            'client_phase_split': <String, Object?>{
              ...read.phases!.toEventFields(),
              if (read.fromJsonMs != null) 'from_json_ms': read.fromJsonMs,
            },
          'payload_bytes': read.payloadBytes,
          'content_length_bytes': read.contentLengthBytes,
          'transfer_size_bytes': read.transferSizeBytes,
          'transfer_size_source': read.transferSizeSource,
          'item_count': payload.items.length,
          'ready_item_count': payload.items
              .where((item) => item.isReady)
              .length,
          'outcome': 'complete',
          'elapsed_ms': read.dioRoundTripMs,
        },
        phase: BootPhase.homeReady,
        owner: 'home_audio_controller',
        outcome: 'complete',
      );
      return HomeAudioState.fromPayload(payload);
    } catch (error, stackTrace) {
      final response = error is DioException ? error.response : null;
      final clientElapsedMs = DateTime.now()
          .difference(startedAt)
          .inMilliseconds;
      final payloadBytes = _intHeader(
        response?.headers,
        AveliObservability.payloadBytesHeader,
      );
      final contentLengthBytes = _intHeader(
        response?.headers,
        Headers.contentLengthHeader,
      );
      BootLog.event(
        'boot.home_audio_request_complete',
        {
          'endpoint_id': 'home_audio',
          'path': '/home/audio',
          'status': 'error',
          'status_class': AveliObservability.httpStatusClass(
            response?.statusCode,
          ),
          'backend_request_id': response?.headers.value(
            AveliObservability.requestIdHeader,
          ),
          'backend_duration_ms': _doubleHeader(
            response?.headers,
            AveliObservability.backendDurationHeader,
          ),
          'client_elapsed_ms': clientElapsedMs,
          'payload_bytes': payloadBytes,
          'content_length_bytes': contentLengthBytes,
          'transfer_size_bytes': contentLengthBytes ?? payloadBytes,
          'transfer_size_source': _transferSizeSource(
            contentLengthBytes: contentLengthBytes,
            payloadBytes: payloadBytes,
          ),
          'ready_item_count': null,
          'outcome': 'failed',
          'failure_class': AveliObservability.failureClass(error),
          'elapsed_ms': clientElapsedMs,
        },
        level: 900,
        phase: BootPhase.homeReady,
        owner: 'home_audio_controller',
        outcome: 'failed',
      );
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<void> refresh({bool silent = false}) {
    final active = _activeRefresh;
    if (active != null) {
      if (silent) {
        return Future<void>.value();
      }
      return _queuedUserRefresh ??= active
          .then((_) => _startRefresh(silent: false))
          .whenComplete(() {
            _queuedUserRefresh = null;
          });
    }
    return _startRefresh(silent: silent);
  }

  Future<void> _startRefresh({required bool silent}) {
    final run = () async {
      if (!silent) {
        state = const AsyncLoading();
      }
      try {
        final snapshot = await _load(limit: kHomeAudioFullQueueLimit);
        state = AsyncData(snapshot);
      } catch (error, stackTrace) {
        if (!silent || state.valueOrNull == null) {
          state = AsyncError(AppFailure.from(error, stackTrace), stackTrace);
        }
      }
    }();
    return _activeRefresh = run.whenComplete(() {
      _activeRefresh = null;
    });
  }
}

double? _doubleHeader(Headers? headers, String name) {
  final value = headers?.value(name);
  if (value == null) return null;
  final normalized = value.trim();
  if (normalized.isEmpty) return null;
  return double.tryParse(normalized);
}

int? _intHeader(Headers? headers, String name) {
  final value = headers?.value(name);
  if (value == null) return null;
  final normalized = value.trim();
  if (normalized.isEmpty) return null;
  return int.tryParse(normalized);
}

String _transferSizeSource({
  required int? contentLengthBytes,
  required int? payloadBytes,
}) {
  if (contentLengthBytes != null) return 'content_length_header';
  if (payloadBytes != null) return 'payload_bytes_header';
  return 'unavailable';
}

final homeAudioProvider =
    AutoDisposeAsyncNotifierProvider<HomeAudioController, HomeAudioState>(
      HomeAudioController.new,
    );
