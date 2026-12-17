import 'dart:math' as math;
import 'dart:ui' show SemanticsRole;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/bootstrap/effects_policy.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/gift_cards/presentation/gift_purchase_button.dart';
import 'package:aveli/shared/navigation/main_menu_destination.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/theme/typography.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/effects_backdrop_filter.dart';

const _motion = Duration(milliseconds: 160);
const _panelRadius = BorderRadius.all(Radius.circular(18));

class MainMenuButton extends ConsumerStatefulWidget {
  const MainMenuButton({super.key, required this.location});

  final Uri location;

  static Widget? forRoute(BuildContext context) {
    if (GoRouter.maybeOf(context) == null ||
        ModalRoute.of(context)?.settings is! Page<Object?>) {
      return null;
    }
    final GoRouterState route;
    try {
      route = GoRouterState.of(context);
    } on GoError {
      return null;
    }
    const browsingRoutes = {
      AppRoute.landingRoot,
      AppRoute.landing,
      AppRoute.home,
      AppRoute.journey,
      AppRoute.courseCatalog,
      AppRoute.courseIntro,
      AppRoute.courseIntroRedirect,
      AppRoute.course,
      AppRoute.lesson,
      AppRoute.specialOffer,
      AppRoute.profile,
      AppRoute.teacherProfile,
      AppRoute.teacherHome,
      AppRoute.community,
      AppRoute.messages,
      AppRoute.settings,
      AppRoute.qualityAssurance,
    };
    return browsingRoutes.contains(route.name)
        ? MainMenuButton(location: route.uri)
        : null;
  }

  @override
  ConsumerState<MainMenuButton> createState() => _MainMenuButtonState();
}

class _MainMenuButtonState extends ConsumerState<MainMenuButton> {
  final _focus = FocusNode(debugLabel: 'Meny');
  bool _open = false;

  @override
  void dispose() {
    _focus.dispose();
    super.dispose();
  }

  bool _decemberOffersOpen() =>
      !ref.read(learnerReleaseUiPolicyProvider).hideCheckout &&
      ref.read(appConfigProvider).stripePurchaseInitiationEnabled &&
      isAdventGiftCampaign(ref.read(giftClockProvider)());

  Future<void> _showMenu() async {
    if (_open) return;
    final navigator = Navigator.of(context);
    final sourceRoute = ModalRoute.of(context);
    final location = widget.location;
    final trigger = context.findRenderObject() as RenderBox;
    final overlay = navigator.overlay!.context.findRenderObject() as RenderBox;
    Offset measureAnchor() => overlay.globalToLocal(
      trigger.localToGlobal(trigger.size.bottomRight(Offset.zero)),
    );
    var anchor = measureAnchor();
    final hideOffers = ref
        .read(learnerReleaseUiPolicyProvider)
        .hideSpecialOfferAcquisitionSurfaces;
    final items = MainMenuDestination.values
        .where((item) => item != MainMenuDestination.offers || !hideOffers)
        .toList(growable: false);
    final noMotion =
        MediaQuery.disableAnimationsOf(context) ||
        EffectsPolicyController.isSafe;
    setState(() => _open = true);
    var activated = false;
    await navigator.push<void>(
      RawDialogRoute<void>(
        barrierLabel: 'Stäng menyn',
        barrierColor: const Color(0x3010252C),
        transitionDuration: noMotion ? Duration.zero : _motion,
        traversalEdgeBehavior: TraversalEdgeBehavior.closedLoop,
        requestFocus: true,
        pageBuilder: (menuContext, animation, secondaryAnimation) {
          return LayoutBuilder(
            builder: (layoutContext, constraints) {
              if (!activated &&
                  animation.status != AnimationStatus.reverse &&
                  trigger.attached &&
                  trigger.hasSize &&
                  overlay.attached &&
                  overlay.hasSize) {
                anchor = measureAnchor();
              }
              final safe = MediaQuery.paddingOf(layoutContext);
              final inset = MediaQuery.viewInsetsOf(layoutContext);
              final rightEdge = constraints.maxWidth - safe.right - 8;
              final leftEdge = safe.left + 8;
              final width = math.min(
                284.0,
                math.max(0.0, rightEdge - leftEdge),
              );
              final left = (anchor.dx - width).clamp(
                leftEdge,
                math.max(leftEdge, rightEdge - width),
              );
              final top = math.max(safe.top + 8, anchor.dy + 8);
              final bottom =
                  constraints.maxHeight -
                  math.max(safe.bottom, inset.bottom) -
                  8;
              return Stack(
                children: [
                  Positioned(
                    top: top,
                    left: left.toDouble(),
                    width: width,
                    child: ConstrainedBox(
                      constraints: BoxConstraints(
                        maxHeight: math.max(0, bottom - top),
                      ),
                      child: _MenuPanel(
                        items: items,
                        location: location,
                        onSelect: (destination) {
                          if (!mounted ||
                              !trigger.attached ||
                              activated ||
                              ModalRoute.of(menuContext)?.isCurrent != true) {
                            return;
                          }
                          activated = true;
                          navigator.pop();
                          destination.open(
                            context,
                            to:
                                destination == MainMenuDestination.offers &&
                                    _decemberOffersOpen()
                                ? RoutePath.giftPackages
                                : null,
                          );
                        },
                      ),
                    ),
                  ),
                ],
              );
            },
          );
        },
        transitionBuilder: (_, animation, secondaryAnimation, child) {
          final eased = animation.drive(CurveTween(curve: Curves.easeOutCubic));
          return FadeTransition(
            opacity: eased,
            child: AnimatedBuilder(
              animation: eased,
              builder: (_, child) => Transform.translate(
                offset: Offset(0, -5 * (1 - eased.value)),
                child: child,
              ),
              child: child,
            ),
          );
        },
      ),
    );
    if (!mounted) return;
    setState(() => _open = false);
    if (sourceRoute?.isCurrent == true) _focus.requestFocus();
  }

  @override
  Widget build(BuildContext context) {
    final noMotion =
        MediaQuery.disableAnimationsOf(context) ||
        EffectsPolicyController.isSafe;
    return MergeSemantics(
      child: Semantics(
        expanded: _open,
        child: DecoratedBox(
          decoration: const ShapeDecoration(
            gradient: kBrandPrimaryGradient,
            shape: StadiumBorder(),
          ),
          child: Padding(
            padding: const EdgeInsets.all(1.5),
            child: Material(
              color: const Color(0xFFF6F8FA),
              shape: const StadiumBorder(),
              clipBehavior: Clip.antiAlias,
              child: TextButton.icon(
                key: const ValueKey('aveli-main-menu-button'),
                focusNode: _focus,
                onPressed: _showMenu,
                style: TextButton.styleFrom(
                  minimumSize: const Size(79, 48),
                  foregroundColor: DesignTokens.bodyTextColor,
                  textStyle: AppTypography.interStyle(
                    Theme.of(context).textTheme.labelLarge,
                    FontWeight.w700,
                  ),
                  visualDensity: VisualDensity.standard,
                  padding: const EdgeInsets.symmetric(horizontal: 11),
                  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                ),
                icon: TweenAnimationBuilder<double>(
                  tween: Tween(end: _open ? 1.0 : 0.0),
                  duration: noMotion ? Duration.zero : _motion,
                  builder: (_, value, child) => AnimatedIcon(
                    size: 18,
                    icon: AnimatedIcons.menu_close,
                    progress: AlwaysStoppedAnimation(value),
                    color: DesignTokens.bodyTextColor,
                  ),
                ),
                label: const Text('Meny'),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _MenuPanel extends StatelessWidget {
  const _MenuPanel({
    required this.items,
    required this.location,
    required this.onSelect,
  });

  final List<MainMenuDestination> items;
  final Uri location;
  final ValueChanged<MainMenuDestination> onSelect;

  @override
  Widget build(BuildContext context) {
    final selected = MainMenuDestination.fromAppUri(location);
    return Semantics(
      namesRoute: true,
      role: SemanticsRole.menu,
      label: 'Huvudmeny',
      explicitChildNodes: true,
      child: DecoratedBox(
        decoration: const BoxDecoration(
          borderRadius: _panelRadius,
          boxShadow: [
            BoxShadow(
              color: Color(0x33182C40),
              offset: Offset(0, 8),
              blurRadius: 22,
            ),
          ],
        ),
        child: ClipRRect(
          borderRadius: _panelRadius,
          child: EffectsBackdropFilter(
            sigmaX: 8,
            sigmaY: 8,
            child: DecoratedBox(
              decoration: BoxDecoration(
                borderRadius: _panelRadius,
                border: Border.all(color: const Color(0xCCFFFFFF)),
                gradient: const LinearGradient(
                  begin: Alignment.topLeft,
                  end: Alignment.bottomRight,
                  colors: [
                    Color(0xEEE2FAF8),
                    Color(0xEDF7F8F2),
                    Color(0xEEF1E6FF),
                  ],
                ),
              ),
              child: Material(
                type: MaterialType.transparency,
                child: CallbackShortcuts(
                  bindings: {
                    const SingleActivator(LogicalKeyboardKey.arrowDown): () =>
                        FocusManager.instance.primaryFocus?.nextFocus(),
                    const SingleActivator(LogicalKeyboardKey.arrowUp): () =>
                        FocusManager.instance.primaryFocus?.previousFocus(),
                  },
                  child: SingleChildScrollView(
                    padding: const EdgeInsets.all(9),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        for (final item in items) ...[
                          if (item == MainMenuDestination.quality)
                            const Divider(
                              height: 11,
                              indent: 12,
                              endIndent: 12,
                              color: Color(0x35596773),
                            ),
                          _MenuRow(
                            item: item,
                            selected: selected == item,
                            autofocus: item == items.first,
                            onPressed: () => onSelect(item),
                          ),
                        ],
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _MenuRow extends StatelessWidget {
  const _MenuRow({
    required this.item,
    required this.selected,
    required this.autofocus,
    required this.onPressed,
  });

  final MainMenuDestination item;
  final bool selected;
  final bool autofocus;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    final radius = BorderRadius.circular(10);
    return MergeSemantics(
      child: Semantics(
        selected: selected,
        role: SemanticsRole.menuItem,
        child: Ink(
          decoration: BoxDecoration(
            borderRadius: radius,
            gradient: selected
                ? const LinearGradient(
                    colors: [Color(0x2D63C7D6), Color(0x34B58CFF)],
                  )
                : null,
          ),
          child: TextButton(
            key: ValueKey('aveli-main-menu-${item.name}'),
            autofocus: autofocus,
            onPressed: onPressed,
            style: TextButton.styleFrom(
              minimumSize: const Size(0, 48),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              visualDensity: VisualDensity.standard,
              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
              foregroundColor: DesignTokens.bodyTextColor,
              shape: RoundedRectangleBorder(borderRadius: radius),
              textStyle: AppTypography.interStyle(
                Theme.of(context).textTheme.bodyMedium?.copyWith(fontSize: 15),
                FontWeight.w500,
              ),
            ),
            child: Row(
              children: [
                Icon(item.icon, size: 20, color: const Color(0xFF37484E)),
                const SizedBox(width: 12),
                Expanded(child: Text(item.label)),
                const SizedBox(width: 6),
                Icon(
                  selected ? Icons.check_rounded : Icons.chevron_right_rounded,
                  size: 18,
                  color: const Color(0xFF596873),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
