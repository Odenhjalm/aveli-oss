import 'dart:async';

import 'package:flutter/material.dart';
import 'package:aveli/features/assessments/presentation/assessment_button_style.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/presentation/assessment_async_view.dart';
import 'package:aveli/features/profile/application/badges_providers.dart';
import 'package:aveli/features/profile/data/badge_models.dart';
import 'package:aveli/shared/widgets/glass_card.dart';

class BadgesSection extends ConsumerStatefulWidget {
  const BadgesSection({super.key, this.onOpenOwnDiploma});

  final ValueChanged<String>? onOpenOwnDiploma;
  @override
  ConsumerState<BadgesSection> createState() => _BadgesSectionState();
}

class _BadgesSectionState extends ConsumerState<BadgesSection> {
  bool _optInChecked = false;
  (String?, int, bool)? _consentIdentity;

  void _decide(CredentialVisibilityDecision decision, BadgesViewState view) {
    final projection = view.projection;
    final owner = view.ownerKey;
    if (!view.canDecide ||
        projection == null ||
        owner == null ||
        ref.read(authSessionScopeProvider).cacheKey != owner) {
      return;
    }
    unawaited(
      ref
          .read(badgesControllerProvider.notifier)
          .decide(
            decision,
            consentTextVersion: projection.consentTextVersion,
            ownerKey: owner,
          ),
    );
  }

  void _refresh() {
    if (ref.read(assessmentPresentationTextsProvider).hasError) {
      ref.invalidate(assessmentPresentationTextsProvider);
    }
    unawaited(ref.read(badgesControllerProvider.notifier).refresh());
  }

  Widget _recovery(SurfaceTextBundle? neutral, {bool loading = false}) =>
      AssessmentAsyncView(
        key: const ValueKey('profile-badges-recovery'),
        text: neutral,
        textId: loading
            ? CredentialTextIds.loading
            : CredentialTextIds.loadFailed,
        retryTextId: CredentialTextIds.retry,
        loading: loading,
        onRetry: loading ? null : _refresh,
      );

  @override
  Widget build(BuildContext context) {
    final owner = ref.watch(
      authSessionScopeProvider.select((scope) => scope.cacheKey),
    );
    final asyncState = ref.watch(badgesControllerProvider);
    final neutral = ref.watch(assessmentPresentationTextsProvider).valueOrNull;
    if (owner == null) {
      _optInChecked = false;
      _consentIdentity = null;
      return const SizedBox.shrink(key: ValueKey('profile-badges-absent'));
    }
    final view = asyncState.valueOrNull;
    if (asyncState.isLoading ||
        asyncState.hasError ||
        view?.ownerKey != owner) {
      _optInChecked = false;
      _consentIdentity = null;
      return _recovery(neutral, loading: asyncState.isLoading);
    }
    final projection = view!.projection;
    if (projection == null) {
      if (view.busy) return _recovery(neutral, loading: true);
      return const SizedBox.shrink(key: ValueKey('profile-badges-absent'));
    }
    final text = projection.text;
    final t = Theme.of(context).textTheme;
    final consentIdentity = (
      owner,
      projection.consentTextVersion,
      view.requiresConsentReview,
    );
    if (_consentIdentity != consentIdentity) {
      _consentIdentity = consentIdentity;
      _optInChecked = false;
    }
    final askFirst =
        (projection.badges.isNotEmpty && !projection.hasChosen) ||
        view.requiresConsentReview;
    final hasToggle = projection.hasChosen;
    final uncertain =
        view.phase == BadgeVisibilityPhase.unconfirmed ||
        view.phase == BadgeVisibilityPhase.refreshing;
    final requiredTexts = {
      CredentialTextIds.badgesSectionTitle,
      if (hasToggle || askFirst) CredentialTextIds.badgesToggle,
      if (askFirst) ...{
        CredentialTextIds.badgesOptinTitle,
        CredentialTextIds.badgesOptinBody,
        CredentialTextIds.badgesOptinAccept,
        CredentialTextIds.badgesOptinDecline,
      },
      if (uncertain) ...{
        view.consentChanged
            ? CredentialTextIds.visibilityConsentChanged
            : CredentialTextIds.visibilitySaveFailed,
        CredentialTextIds.visibilityRefresh,
      },
      if (view.refreshFailed) CredentialTextIds.loadFailed,
    };
    final identity = text.identities[CredentialTextIds.bundleId];
    final hasCommandIdentity =
        identity != null &&
        identity.locale == 'sv-SE' &&
        identity.version.trim().isNotEmpty &&
        identity.hash.trim().isNotEmpty;
    final hasRequiredTexts = requiredTexts.every((id) {
      final value = text.textOrNull(id);
      return value != null &&
          value.trim().isNotEmpty &&
          !value.contains('{') &&
          !value.contains('}');
    });
    if (!hasRequiredTexts ||
        ((hasToggle || askFirst || uncertain) && !hasCommandIdentity)) {
      return _recovery(neutral, loading: view.busy);
    }
    return GlassCard(
      key: const ValueKey('profile-badges'),
      opacity: 1,
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            text.text(CredentialTextIds.badgesSectionTitle),
            style: t.titleMedium?.copyWith(fontWeight: FontWeight.w700),
          ),
          for (final badge in projection.badges) ...[
            const SizedBox(height: 8),
            Row(
              key: ValueKey('profile-badge-${badge.stableKey}'),
              children: [
                Icon(
                  badge.kind == CredentialBadgeKind.diploma
                      ? Icons.workspace_premium_rounded
                      : Icons.check_circle_rounded,
                  size: 20,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child:
                      badge.kind == CredentialBadgeKind.diploma &&
                          widget.onOpenOwnDiploma != null
                      ? TextButton(
                          onPressed: () {
                            if (view.ownerKey != null &&
                                view.ownerKey ==
                                    ref
                                        .read(authSessionScopeProvider)
                                        .cacheKey) {
                              widget.onOpenOwnDiploma!(badge.courseFamilyId);
                            }
                          },
                          child: Text(badge.label, style: t.bodyMedium),
                        )
                      : Text(badge.label, style: t.bodyMedium),
                ),
              ],
            ),
          ],
          if (view.busy) const LinearProgressIndicator(),
          if (uncertain) ...[
            const SizedBox(height: 12),
            Text(
              text.text(
                view.consentChanged
                    ? CredentialTextIds.visibilityConsentChanged
                    : CredentialTextIds.visibilitySaveFailed,
              ),
              key: const ValueKey('profile-badges-visibility-unconfirmed'),
            ),
            if (view.refreshFailed)
              Text(text.text(CredentialTextIds.loadFailed)),
            TextButton(
              key: const ValueKey('profile-badges-visibility-refresh'),
              onPressed: view.busy ? null : _refresh,
              child: Text(text.text(CredentialTextIds.visibilityRefresh)),
            ),
          ],
          if (hasToggle) ...[
            const SizedBox(height: 8),
            SwitchListTile(
              key: const ValueKey('profile-badges-toggle'),
              value: projection.badgesVisible == true,
              onChanged: !view.canDecide || view.requiresConsentReview
                  ? null
                  : (value) => _decide(
                      value
                          ? CredentialVisibilityDecision.shown
                          : CredentialVisibilityDecision.hidden,
                      view,
                    ),
              contentPadding: EdgeInsets.zero,
              title: Text(text.text(CredentialTextIds.badgesToggle)),
            ),
          ],
          if (askFirst) ...[
            const SizedBox(height: 16),
            Text(
              text.text(CredentialTextIds.badgesOptinTitle),
              key: const ValueKey('profile-badges-optin-title'),
              style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 6),
            Text(
              text.text(CredentialTextIds.badgesOptinBody),
              style: t.bodySmall,
            ),
            CheckboxListTile(
              key: const ValueKey('profile-badges-optin-check'),
              value: _optInChecked,
              onChanged: !view.canDecide
                  ? null
                  : (value) => setState(() => _optInChecked = value ?? false),
              controlAffinity: ListTileControlAffinity.leading,
              contentPadding: EdgeInsets.zero,
              title: Text(text.text(CredentialTextIds.badgesToggle)),
            ),
            Wrap(
              spacing: 12,
              runSpacing: 8,
              children: [
                FilledButton(
                  style: assessmentFilledButtonStyle(),
                  key: const ValueKey('profile-badges-optin-accept'),
                  onPressed: !view.canDecide || !_optInChecked
                      ? null
                      : () => _decide(CredentialVisibilityDecision.shown, view),
                  child: Text(text.text(CredentialTextIds.badgesOptinAccept)),
                ),
                TextButton(
                  key: const ValueKey('profile-badges-optin-decline'),
                  onPressed: !view.canDecide
                      ? null
                      : () =>
                            _decide(CredentialVisibilityDecision.hidden, view),
                  child: Text(text.text(CredentialTextIds.badgesOptinDecline)),
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}
