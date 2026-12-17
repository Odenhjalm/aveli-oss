import 'package:aveli/features/pro/member/pro_decision_notices.dart';
import 'dart:math' as math;

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:aveli/features/payments/presentation/company_session_entry.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/domain/models/user_access.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/application/home_dashboard_release_coordinator.dart';
import 'package:aveli/features/home/application/home_entry_view_provider.dart';
import 'package:aveli/features/home/data/home_entry_view_repository.dart';
import 'package:aveli/features/home/application/home_player_startup_metrics.dart';
import 'package:aveli/features/home/widgets/continue_learning_card.dart';
import 'package:aveli/features/home/widgets/home_classrooms_section.dart';
import 'package:aveli/features/home/widgets/home_event_constellation_section.dart';
import 'package:aveli/features/home/widgets/home_owned_courses_section.dart';
import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';
import 'package:aveli/features/payments/data/teacher_session_providers.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/navigation/app_chrome_navigation.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/brand_progress_bar.dart';
import 'package:aveli/shared/widgets/courses_showcase_section.dart';
import 'package:aveli/shared/widgets/learner_room_container.dart';
import 'package:aveli/shared/widgets/menu_section_status.dart';
import 'package:aveli/shared/widgets/top_nav_action_buttons.dart';
import 'package:aveli/core/bootstrap/auth_boot_page.dart';
import 'package:aveli/widgets/app_logo.dart';
import 'package:aveli/widgets/base_page.dart';

const Duration _kEntryViewFocusRefreshFloor = Duration(seconds: 30);

class HomeDashboardPage extends ConsumerWidget {
  const HomeDashboardPage({super.key, this.initialSection});

  final String? initialSection;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final invitedOnly = ref.watch(
      authControllerProvider.select(
        (state) =>
            state.entryState?.canEnterApp == false &&
            state.entryState?.hasLiveLessonInvitation == true,
      ),
    );
    if (invitedOnly) return const _InvitedHome();
    return switch (initialSection) {
      'my-courses' => const _HomeMenuSection(ownedCourses: true),
      'classrooms' => const _HomeMenuSection(ownedCourses: false),
      _ => const _HomeDashboard(),
    };
  }
}

void _openHomeLiveEvent(BuildContext context, HomeEntryCelestialEvent event) {
  final action = event.action;
  final room = action.canonicalClassroomId;
  if (!action.enabled || room == null) return;
  final query = {
    if (action.invitedLessonId case final lesson?) 'live_lesson': lesson,
  };
  if (kIsWeb) {
    context.goNamed(
      AppRoute.classroom,
      pathParameters: {'classroomId': room},
      queryParameters: query,
    );
  } else {
    context.pushNamed(
      AppRoute.classroom,
      pathParameters: {'classroomId': room},
      queryParameters: query,
    );
  }
}

Future<void> _settleRefresh<T>(Future<T> refresh) async {
  try {
    await refresh;
  } catch (_) {
  }
}

class _InvitedHome extends ConsumerWidget {
  const _InvitedHome();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final entry = ref.watch(invitedHomeProvider);
    return AppScaffold(
      title: '',
      showHomeAction: false,
      disableBack: true,
      logoSize: 0,
      onRefresh: () => _settleRefresh(ref.refresh(invitedHomeProvider.future)),
      sliverBody: SliverToBoxAdapter(
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: entry.when(
            loading: () => const MenuSectionStatus(title: 'Klassrum'),
            error: (_, _) => MenuSectionStatus(
              title: 'Klassrum',
              message: 'Dina klassrum kunde inte hämtas.',
              onRetry: () => ref.invalidate(invitedHomeProvider),
            ),
            data: (home) => Column(
              children: [
                HomeEventConstellationSection(
                  timeline: home.celestialTimeline,
                  onOpenEvent: (event) => _openHomeLiveEvent(context, event),
                ),
                HomeClassroomsSection(
                  classrooms: home.classrooms,
                  focused: home.classrooms.isEmpty,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _HomeMenuSection extends ConsumerWidget {
  const _HomeMenuSection({required this.ownedCourses});

  final bool ownedCourses;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final canEnter = ref.watch(
      authControllerProvider.select(
        (state) => state.entryState?.canEnterApp == true,
      ),
    );
    if (!canEnter) return const AuthBootPage();

    final title = ownedCourses ? 'Mina kurser' : 'Klassrum';
    final Widget content;
    if (ownedCourses) {
      content = const HomeOwnedCoursesSection(focused: true);
    } else {
      final entry = ref.watch(homeEntryViewProvider);
      final data = entry.valueOrNull;
      content = data != null
          ? HomeClassroomsSection(classrooms: data.classrooms, focused: true)
          : MenuSectionStatus(
              title: title,
              message: entry.hasError
                  ? 'Dina klassrum kunde inte hämtas.'
                  : null,
              onRetry: entry.hasError
                  ? () => ref.invalidate(homeEntryViewProvider)
                  : null,
            );
    }
    return AppScaffold(
      title: '',
      showHomeAction: false,
      logoSize: 0,
      maxContentWidth: 1200,
      actions: const [TopNavActionButtons()],
      scrollViewKey: PageStorageKey<String>('home-section-$title'),
      sliverBody: SliverToBoxAdapter(child: content),
    );
  }
}

class _HomeDashboard extends ConsumerStatefulWidget {
  const _HomeDashboard();

  @override
  ConsumerState<_HomeDashboard> createState() => _HomeDashboardPageState();
}

class _HomeDashboardPageState extends ConsumerState<_HomeDashboard>
    with WidgetsBindingObserver {
  static const double _baseContentTopPadding = 118;
  GoRouter? _router;
  bool _homeRouteWasVisible = false;
  bool _homeMountReportScheduled = false;
  bool _homeMountReported = false;
  ProviderSubscription<AsyncValue<HomeEntryViewPayload>>? _entryViewSettleSub;

  DateTime? _entryViewLastSettledAt;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _entryViewSettleSub = ref.listenManual<AsyncValue<HomeEntryViewPayload>>(
      homeEntryViewProvider,
      (previous, next) {
        if (next.isLoading) {
          return;
        }
        if (next.hasValue || next.hasError) {
          _entryViewLastSettledAt = ref.read(
            homeEntryViewRefreshClockProvider,
          )();
        }
      },
    );
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final router = GoRouter.of(context);
    if (identical(_router, router)) {
      return;
    }
    _router?.routeInformationProvider.removeListener(_handleRouteChange);
    _router = router;
    _homeRouteWasVisible = _isHomeRoute(
      router.routeInformationProvider.value.uri,
    );
    router.routeInformationProvider.addListener(_handleRouteChange);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _entryViewSettleSub?.close();
    _router?.routeInformationProvider.removeListener(_handleRouteChange);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && _isCurrentHomeRoute()) {
      final entryView = ref.read(homeEntryViewProvider);
      if (!_entryViewIsTerminal(entryView)) {
        return;
      }
      final settledAt = _entryViewLastSettledAt;
      if (settledAt != null &&
          ref.read(homeEntryViewRefreshClockProvider)().difference(settledAt) <
              _kEntryViewFocusRefreshFloor) {
        return;
      }
      ref.invalidate(homeEntryViewProvider);
    }
  }

  void _handleRouteChange() {
    final router = _router;
    if (!mounted || router == null) {
      return;
    }
    final isHomeRoute = _isHomeRoute(router.routeInformationProvider.value.uri);
    if (isHomeRoute && !_homeRouteWasVisible) {
      final entryView = ref.read(homeEntryViewProvider);
      if (_entryViewIsTerminal(entryView)) {
        ref.invalidate(homeEntryViewProvider);
      }
    }
    _homeRouteWasVisible = isHomeRoute;
  }

  bool _entryViewIsTerminal(AsyncValue<HomeEntryViewPayload> entryView) {
    if (entryView.isLoading) {
      return false;
    }
    return entryView.hasValue || entryView.hasError;
  }

  bool _isCurrentHomeRoute() {
    final router = _router;
    if (router == null) {
      return false;
    }
    return _isHomeRoute(router.routeInformationProvider.value.uri);
  }

  bool _isHomeRoute(Uri uri) {
    final path = uri.path;
    return path == RoutePath.home || path == '/';
  }

  void _scheduleHomeMountReport() {
    if (_homeMountReportScheduled || _homeMountReported) {
      return;
    }
    _homeMountReportScheduled = true;
    final mountedAt = DateTime.now();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _homeMountReportScheduled = false;
      if (!mounted || _homeMountReported || !_isCurrentHomeRoute()) {
        return;
      }
      final entryState = ref.read(authControllerProvider).entryState;
      if (entryState?.canEnterApp != true) {
        return;
      }
      _homeMountReported = true;
      ref
          .read(homePlayerStartupMetricsProvider.notifier)
          .startHomeDashboardMount(
            mountedAt: mountedAt,
            guardResult: 'can_enter_app',
            canEnterApp: true,
            surfaceClass: 'home',
            visibleAfterGuard: true,
          );
    });
  }

  @override
  Widget build(BuildContext context) {
    final entryState = ref.watch(
      authControllerProvider.select((state) => state.entryState),
    );
    if (entryState?.canEnterApp != true) {
      return const AuthBootPage();
    }
    _scheduleHomeMountReport();
    ref.watch(homeDashboardReleaseCoordinatorProvider);

    final access = UserAccessState(
      profile: null,
      effectiveProfile: null,
      entryState: entryState,
    );
    final releasePolicy = ref.watch(learnerReleaseUiPolicyProvider);
    final startupMetrics = ref.watch(homePlayerStartupMetricsProvider);
    final dashboardPayloadsReleased =
        startupMetrics.shouldRenderDashboardPayloads;
    final bookingOpen =
        access.canEnterApp &&
        (ref.watch(bookingEntryOpenProvider).asData?.value ?? false);
    final navItems =
        AppChromeNavigation.visibleActions(
              AppChromeNavigation.homeDashboardActions,
              access,
              bookingOpen: bookingOpen,
            )
            .where((item) {
              if (!releasePolicy.hideTeacherStudioAdminEconomy) return true;
              return item != AppChromeNavItem.teacherCommunication &&
                  item != AppChromeNavItem.mediaControl;
            })
            .toList(growable: false);

    return AppScaffold(
      title: '',
      disableBack: true,
      showHomeAction: false,
      logoSize: 0,
      maxContentWidth: 1320,
      contentPadding: EdgeInsets.zero,
      ambientMediaPadding: const EdgeInsets.fromLTRB(20, 4, 20, 10),
      actions: [_HomeDashboardNavigationGroup(items: navItems)],
      background: FullBleedBackground(
        alignment: Alignment.center,
        topOpacity: 0.22,
        overlayColor: Theme.of(context).brightness == Brightness.dark
            ? const Color(0xFF000000).withValues(alpha: 0.3)
            : const Color(0xFFFFE2B8).withValues(alpha: 0.16),
      ),
      scrollViewKey: const PageStorageKey<String>(
        'home-dashboard-vertical-scroll',
      ),
      scrollPhysics: const AlwaysScrollableScrollPhysics(
        parent: ClampingScrollPhysics(),
      ),
      onRefresh: () async {
        await Future.wait([
          _settleRefresh(
            ref.refresh(
              discoveryFeedProvider(DiscoveryFeedSurface.home).future,
            ),
          ),
          _settleRefresh(ref.refresh(homeEntryViewProvider.future)),
          ref.read(homeAudioProvider.notifier).refresh(),
        ]);
        ref.invalidate(myCoursesProvider);
        await _settleRefresh(
          ref.read(authControllerProvider.notifier).refreshEntryState(),
        );
      },
      sliverBody: SliverToBoxAdapter(
        child: LearnerRoomContainerGate(
          child: LayoutBuilder(
            builder: (context, constraints) {
              final isWide = constraints.maxWidth >= 900;
              final pagePadding = EdgeInsets.fromLTRB(
                20,
                _baseContentTopPadding,
                20,
                44,
              );
              final terminalLogoSize = math.min(
                isWide ? 160.0 : 140.0,
                math.max(96.0, (constraints.maxWidth - 40) / 2.4),
              );
              return Padding(
                padding: pagePadding,
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Align(alignment: Alignment.center, child: CompanySessionEntry()),
                    const SizedBox(height: 12),
                    _DashboardPayloadReveal(
                      dashboardPayloadsReleased: dashboardPayloadsReleased,
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Center(
                            child: ConstrainedBox(
                              constraints: BoxConstraints(
                                maxWidth: isWide ? 860 : 720,
                              ),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.stretch,
                                children: [
                                  const ProDecisionNotices(),
                                  if (!releasePolicy.hideCheckout &&
                                      entryState?.canUpgradeFreeMembership ==
                                          true)
                                    Align(
                                      alignment: Alignment.centerLeft,
                                      child: OutlinedButton(
                                        onPressed: () => context.push(
                                          RoutePath.checkoutMembership,
                                        ),
                                        child: const Text('Bli prenumerant'),
                                      ),
                                    ),
                                  const _HomeCoursesShowcaseArea(),
                                ],
                              ),
                            ),
                          ),
                          const HomeOwnedCoursesSection(),
                        ],
                      ),
                    ),
                    Padding(
                      key: const ValueKey<String>('home-terminal-logo'),
                      padding: const EdgeInsets.only(top: 20),
                      child: Center(
                        child: AppLogo(
                          size: terminalLogoSize,
                          applyTopSafeArea: false,
                        ),
                      ),
                    ),
                    const LegalLinks(
                      key: ValueKey<String>('home-legal-footer'),
                      includeBottomSafePadding: false,
                    ),
                  ],
                ),
              );
            },
          ),
        ),
      ),
    );
  }
}

class _DashboardPayloadReveal extends StatefulWidget {
  const _DashboardPayloadReveal({
    required this.dashboardPayloadsReleased,
    required this.child,
  });

  final bool dashboardPayloadsReleased;
  final Widget child;

  @override
  State<_DashboardPayloadReveal> createState() =>
      _DashboardPayloadRevealState();
}

const Duration _kDashboardRevealDuration = Duration(milliseconds: 200);

bool _revealEligible({required bool dashboardPayloadsReleased}) =>
    dashboardPayloadsReleased;

class _DashboardPayloadRevealState extends State<_DashboardPayloadReveal> {
  bool _revealed = false;

  @override
  void initState() {
    super.initState();
    _revealed = _revealEligible(
      dashboardPayloadsReleased: widget.dashboardPayloadsReleased,
    );
  }

  @override
  void didUpdateWidget(covariant _DashboardPayloadReveal oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!_revealed &&
        _revealEligible(
          dashboardPayloadsReleased: widget.dashboardPayloadsReleased,
        )) {
      _revealed = true;
    }
  }

  @override
  Widget build(BuildContext context) {
    return IgnorePointer(
      ignoring: !_revealed,
      child: AnimatedOpacity(
        opacity: _revealed ? 1 : 0,
        duration: _kDashboardRevealDuration,
        curve: Curves.easeOut,
        child: widget.child,
      ),
    );
  }
}

class _HomeDashboardNavigationGroup extends StatelessWidget {
  const _HomeDashboardNavigationGroup({required this.items});

  final List<AppChromeNavItem> items;

  @override
  Widget build(BuildContext context) {
    return Wrap(
      spacing: 0,
      runSpacing: 0,
      alignment: WrapAlignment.end,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [for (final item in items) AppChromeNavIconButton(item: item)],
    );
  }
}

class _HomeCoursesShowcaseArea extends ConsumerWidget {
  const _HomeCoursesShowcaseArea();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(homeEntryViewProvider);

    final entryView = async.valueOrNull;
    final hasData = entryView != null;
    final isRefreshing = async.isLoading;
    final continueLearning = entryView?.continueLearning;
    final continueLearningTarget = continueLearning?.target;
    final currentLessonTitlesByCourseId = continueLearningTarget == null
        ? const <String, String>{}
        : <String, String>{
            continueLearningTarget.courseId: continueLearningTarget.lessonTitle,
          };
    final continueLearningAccessory = continueLearning?.shouldRenderCard == true
        ? ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 430),
            child: ContinueLearningCard(
              key: const ValueKey('home-continue-learning-card'),
              continueLearning: continueLearning!,
              onOpenLesson: (lessonId) => context.pushNamed(
                AppRoute.lesson,
                pathParameters: {'id': lessonId},
              ),
            ),
          )
        : null;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (isRefreshing)
          Semantics(label: 'Uppdaterar', child: const BrandProgressBar()),
        if (!hasData && async.hasError)
          _HomeEntryViewErrorState(
            onRetry: () => ref.invalidate(homeEntryViewProvider),
          )
        else if (!hasData)
          const _HomeEntryViewSkeleton(),
        if (hasData && entryView.celestialTimeline.hasEvents)
          HomeEventConstellationSection(
            timeline: entryView.celestialTimeline,
            currentLessonTitlesByCourseId: currentLessonTitlesByCourseId,
            onOpenEvent: (event) {
              final action = event.action;
              if (!action.enabled) {
                return;
              }
              switch (action.type) {
                case 'open_lesson':
                  final lessonId = action.lessonId?.trim();
                  if (lessonId == null || lessonId.isEmpty) return;
                  context.pushNamed(
                    AppRoute.lesson,
                    pathParameters: {'id': lessonId},
                  );
                  return;
                case 'open_course_entry':
                  final courseSlug = action.courseSlug?.trim();
                  if (courseSlug == null || courseSlug.isEmpty) return;
                  context.pushNamed(
                    AppRoute.course,
                    pathParameters: {'slug': courseSlug},
                  );
                  return;
                case 'open_special_offer':
                  final authorityContext = action.specialOfferAuthorityContext;
                  if (authorityContext == null) return;
                  openSpecialOfferFromAuthorityContext(
                    context,
                    authorityContext: authorityContext,
                  );
                  return;
                case 'open_intro_selection':
                  if (action.route != RoutePath.courseIntroRedirect) return;
                  context.pushNamed(AppRoute.courseIntroRedirect);
                  return;
                case 'open_live_event':
                  _openHomeLiveEvent(context, event);
                  return;
                default:
                  return;
              }
            },
          ),
        if (hasData) HomeClassroomsSection(classrooms: entryView.classrooms),
        CoursesShowcaseSection(
          title: 'Utforska kurser',
          layout: CoursesShowcaseLayout.vertical,
          desktop: const CoursesShowcaseDesktop(columns: 2, rows: 3),
          includeOuterChrome: false,
          showHeroBadge: false,
          showSeeAll: true,
          centerScaledContent: true,
          headerAccessory: continueLearningAccessory,
          ctaGradient: kBrandBluePurpleGradient,
          tileScale: 0.85,
          tileTextColor: DesignTokens.bodyTextColor,
          gridCrossAxisSpacing: 2,
          gridMainAxisSpacing: 2,
        ),
      ],
    );
  }
}

class _HomeEntryViewSkeleton extends StatelessWidget {
  const _HomeEntryViewSkeleton();

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: const [
        _SkeletonBlock(
          identifier: 'home-classroom-skeleton',
          label: 'Laddar klassrum',
          height: 168,
        ),
        SizedBox(height: 12),
        _SkeletonBlock(
          identifier: 'home-celestial-skeleton',
          label: 'Laddar kurser',
          height: 220,
        ),
      ],
    );
  }
}

class _SkeletonBlock extends StatelessWidget {
  const _SkeletonBlock({
    required this.identifier,
    required this.label,
    required this.height,
  });

  final String identifier;
  final String label;
  final double height;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      container: true,
      identifier: identifier,
      label: label,
      child: Container(
        height: height,
        margin: const EdgeInsets.symmetric(horizontal: 12),
        decoration: BoxDecoration(
          color: Colors.white.withValues(alpha: 0.05),
          borderRadius: BorderRadius.circular(18),
        ),
      ),
    );
  }
}

class _HomeEntryViewErrorState extends StatelessWidget {
  const _HomeEntryViewErrorState({required this.onRetry});

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: 'Kunde inte ladda innehållet',
      child: Container(
        margin: const EdgeInsets.symmetric(horizontal: 12),
        padding: const EdgeInsets.all(20),
        decoration: BoxDecoration(
          color: Colors.white.withValues(alpha: 0.05),
          borderRadius: BorderRadius.circular(18),
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Innehållet kunde inte laddas',
              style: Theme.of(context).textTheme.titleMedium?.copyWith(
                color: DesignTokens.bodyTextColor,
              ),
            ),
            const SizedBox(height: 6),
            Text(
              'Vi kunde inte hämta dina klassrum och kurser just nu.',
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                color: DesignTokens.bodyTextColor.withValues(alpha: 0.8),
              ),
            ),
            const SizedBox(height: 14),
            Align(
              alignment: Alignment.centerLeft,
              child: FilledButton(
                key: const ValueKey('home-entry-view-retry'),
                onPressed: onRetry,
                child: const Text('Försök igen'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
