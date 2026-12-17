import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/shared/media/processing/video_effects_processor.dart';

final class AutomaticMaskOwnerTrialSurface {
  AutomaticMaskOwnerTrialSurface({
    required this.selection,
    required this.texts,
  });

  final AutomaticMaskTrialSelection? selection;
  final Map<String, String> texts;
  bool get available => selection != null;

  factory AutomaticMaskOwnerTrialSurface.fromJson(
    Map<String, dynamic> data, {
    required String classroomId,
    DateTime? now,
  }) {
    const keys = {'state', 'candidate_version', 'expires_at_ms', 'texts'};
    const textKeys = {
      'title',
      'description',
      'start',
      'stop',
      'preparing',
      'active',
      'failed',
      'expired',
    };
    if (data.length != keys.length || !data.keys.every(keys.contains)) {
      throw const FormatException('Invalid owner trial projection');
    }
    final rawTexts = data['texts'];
    if (rawTexts is! Map<String, dynamic> ||
        rawTexts.length != textKeys.length ||
        !rawTexts.keys.every(textKeys.contains) ||
        rawTexts.values.any((text) => text is! String || text.trim().isEmpty)) {
      throw const FormatException('Invalid owner trial copy');
    }
    final texts = Map<String, String>.unmodifiable(
      rawTexts.cast<String, String>(),
    );
    if (data['state'] == 'unavailable' &&
        data['candidate_version'] == null &&
        data['expires_at_ms'] == null) {
      return AutomaticMaskOwnerTrialSurface(selection: null, texts: texts);
    }
    final expires = data['expires_at_ms'];
    final instant = (now ?? DateTime.now()).millisecondsSinceEpoch;
    if (data['state'] != 'available' ||
        data['candidate_version'] !=
            AutomaticMaskTrialSelection.supportedVersion ||
        expires is! int ||
        expires <= instant ||
        expires > instant + 300000 ||
        !RegExp(
          r'^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$',
        ).hasMatch(classroomId)) {
      throw const FormatException('Invalid or expired owner trial authority');
    }
    return AutomaticMaskOwnerTrialSurface(
      selection: AutomaticMaskTrialSelection(
        candidateVersion: AutomaticMaskTrialSelection.supportedVersion,
        classroomId: classroomId,
        expiresAtMs: expires,
      ),
      texts: texts,
    );
  }
}

class AutomaticMaskOwnerTrialRepository {
  AutomaticMaskOwnerTrialRepository(this.client, {required this.isCurrent});
  final ApiClient client;
  final bool Function() isCurrent;
  final Set<CancelToken> _pending = {};
  bool _closed = false;

  Future<AutomaticMaskOwnerTrialSurface> fetch(String classroomId) async {
    if (_closed || !isCurrent()) throw StateError('owner_trial_superseded');
    final token = CancelToken();
    _pending.add(token);
    try {
      final response = await client.raw
          .get<Map<String, dynamic>>(
            '/studio/classrooms/${Uri.encodeComponent(classroomId)}/video-effects/owner-trial',
            cancelToken: token,
            options: Options(receiveTimeout: const Duration(seconds: 5)),
          )
          .timeout(
            const Duration(seconds: 5),
            onTimeout: () {
              token.cancel();
              throw TimeoutException('owner_trial_unavailable');
            },
          );
      if (_closed ||
          !isCurrent() ||
          token.isCancelled ||
          response.data == null) {
        throw StateError('owner_trial_superseded');
      }
      return AutomaticMaskOwnerTrialSurface.fromJson(
        response.data!,
        classroomId: classroomId,
      );
    } finally {
      _pending.remove(token);
    }
  }

  void dispose() {
    _closed = true;
    for (final token in _pending.toList()) {
      token.cancel();
    }
    _pending.clear();
  }
}

final automaticMaskOwnerTrialRepositoryProvider =
    Provider.autoDispose<AutomaticMaskOwnerTrialRepository>((ref) {
      final scope = ref.watch(
        authSessionScopeProvider.select((value) => value.cacheKey),
      );
      final repository = AutomaticMaskOwnerTrialRepository(
        ref.watch(apiClientProvider),
        isCurrent: () => ref.read(authSessionScopeProvider).cacheKey == scope,
      );
      ref.onDispose(repository.dispose);
      return repository;
    });
