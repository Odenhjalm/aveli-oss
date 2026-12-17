import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/profile/data/badge_models.dart';
import 'package:aveli/features/profile/data/badges_api.dart';

final badgesApiProvider = Provider<BadgesApi>((ref) {
  final client = ref.watch(apiClientProvider);
  return BadgesApi(client);
});

enum BadgeVisibilityPhase { confirmed, saving, unconfirmed, refreshing }

@immutable
class BadgesViewState {
  const BadgesViewState({
    required this.ownerKey,
    required this.projection,
    this.phase = BadgeVisibilityPhase.confirmed,
    this.consentChanged = false,
    this.requiresConsentReview = false,
    this.refreshFailed = false,
  });
  final String? ownerKey;
  final CredentialBadgesProjection? projection;
  final BadgeVisibilityPhase phase;
  final bool consentChanged;
  final bool requiresConsentReview;
  final bool refreshFailed;
  bool get canDecide =>
      projection != null && phase == BadgeVisibilityPhase.confirmed;
  bool get busy =>
      phase == BadgeVisibilityPhase.saving ||
      phase == BadgeVisibilityPhase.refreshing;
}

class BadgesController extends AutoDisposeAsyncNotifier<BadgesViewState> {
  int _epoch = 0;
  bool _disposed = false;

  @override
  Future<BadgesViewState> build() async {
    final owner = ref.watch(
      authSessionScopeProvider.select((scope) => scope.cacheKey),
    );
    final api = ref.watch(badgesApiProvider);
    _epoch += 1;
    _disposed = false;
    ref.onDispose(() {
      _disposed = true;
      _epoch += 1;
    });
    if (owner == null) {
      return const BadgesViewState(ownerKey: null, projection: null);
    }
    return BadgesViewState(ownerKey: owner, projection: await api.fetch());
  }

  bool _live(int epoch, String? owner) =>
      !_disposed &&
      epoch == _epoch &&
      owner != null &&
      ref.read(authSessionScopeProvider).cacheKey == owner;

  Future<void> decide(
    CredentialVisibilityDecision decision, {
    required int consentTextVersion,
    required String ownerKey,
  }) async {
    final current = state.valueOrNull;
    final projection = current?.projection;
    if (state.isLoading ||
        state.hasError ||
        current == null ||
        projection == null ||
        !current.canDecide ||
        current.ownerKey != ownerKey ||
        current.ownerKey != ref.read(authSessionScopeProvider).cacheKey) {
      return;
    }
    if (consentTextVersion != projection.consentTextVersion) {
      state = AsyncData(
        BadgesViewState(
          ownerKey: current.ownerKey,
          projection: projection,
          phase: BadgeVisibilityPhase.unconfirmed,
          consentChanged: true,
          requiresConsentReview: true,
        ),
      );
      return;
    }
    final epoch = _epoch;
    final api = ref.read(badgesApiProvider);
    state = AsyncData(
      BadgesViewState(
        ownerKey: current.ownerKey,
        projection: projection,
        phase: BadgeVisibilityPhase.saving,
        requiresConsentReview: current.requiresConsentReview,
      ),
    );
    try {
      final result = await api.decide(
        CredentialVisibilityDecisionRequest(
          decision: decision,
          consentTextVersion: consentTextVersion,
        ),
      );
      if (!_live(epoch, current.ownerKey)) return;
      if (result.consentTextVersion != consentTextVersion) {
        throw StateError('Visibility acknowledgement changed accepted version');
      }
      state = AsyncData(
        BadgesViewState(
          ownerKey: current.ownerKey,
          projection: CredentialBadgesProjection(
            badges: projection.badges,
            badgesVisible: result.badgesVisible,
            consentTextVersion: projection.consentTextVersion,
            text: projection.text,
          ),
        ),
      );
    } catch (error, stackTrace) {
      if (!_live(epoch, current.ownerKey)) return;
      if (error is UnauthorizedFailure || error is NotFoundFailure) {
        state = AsyncError(error, stackTrace);
        return;
      }
      state = AsyncData(
        BadgesViewState(
          ownerKey: current.ownerKey,
          projection: projection,
          phase: BadgeVisibilityPhase.unconfirmed,
          consentChanged: error is CredentialVisibilityConsentChanged,
          requiresConsentReview:
              current.requiresConsentReview ||
              error is CredentialVisibilityConsentChanged,
        ),
      );
    }
  }

  Future<void> refresh() async {
    final current = state.hasError ? null : state.valueOrNull;
    final owner = ref.read(authSessionScopeProvider).cacheKey;
    if (owner == null || state.isLoading || current?.busy == true) return;
    final epoch = _epoch;
    final api = ref.read(badgesApiProvider);
    final previous = current?.ownerKey == owner ? current?.projection : null;
    state = AsyncData(
      BadgesViewState(
        ownerKey: owner,
        projection: previous,
        phase: BadgeVisibilityPhase.refreshing,
        consentChanged: current?.consentChanged ?? false,
        requiresConsentReview: current?.requiresConsentReview ?? false,
      ),
    );
    try {
      final projection = await api.fetch();
      if (!_live(epoch, owner)) return;
      state = AsyncData(
        BadgesViewState(
          ownerKey: owner,
          projection: projection,
          requiresConsentReview:
              projection != null &&
              (current?.requiresConsentReview == true ||
                  current?.consentChanged == true ||
                  (previous != null &&
                      previous.consentTextVersion !=
                          projection.consentTextVersion)),
        ),
      );
    } catch (error, stackTrace) {
      if (!_live(epoch, owner)) return;
      if (previous == null ||
          error is UnauthorizedFailure ||
          error is NotFoundFailure) {
        state = AsyncError(error, stackTrace);
      } else {
        state = AsyncData(
          BadgesViewState(
            ownerKey: owner,
            projection: previous,
            phase: BadgeVisibilityPhase.unconfirmed,
            consentChanged: current?.consentChanged ?? false,
            requiresConsentReview: current?.requiresConsentReview ?? false,
            refreshFailed: true,
          ),
        );
      }
    }
  }
}

final badgesControllerProvider =
    AsyncNotifierProvider.autoDispose<BadgesController, BadgesViewState>(
      BadgesController.new,
    );
