import 'dart:async';
import 'dart:math' as math;
import 'package:aveli/features/payments/presentation/company_session_entry.dart';
import 'package:flutter/material.dart';
// ignore_for_file: use_build_context_synchronously
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:url_launcher/url_launcher_string.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/shared/navigation/main_menu_destination.dart';
import 'package:aveli/core/env/env_state.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/landing/application/landing_providers.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/effects_backdrop_filter.dart';
import 'package:aveli/shared/widgets/app_avatar.dart';
import 'package:aveli/shared/widgets/card_text.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/widgets/courses_showcase_section.dart';
import 'package:aveli/shared/widgets/semantic_text.dart';
import 'package:aveli/core/bootstrap/effects_policy.dart';
import 'package:aveli/widgets/app_logo.dart';
import 'package:aveli/widgets/base_page.dart';

const Size _backgroundImageSize = Size(1536, 1024);

class LandingPage extends ConsumerStatefulWidget {
  const LandingPage({super.key});

  @override
  ConsumerState<LandingPage> createState() => _LandingPageState();
}

class _LandingPageState extends ConsumerState<LandingPage> {
  final _scroll = ScrollController();
  double _offset = 0.0;

  bool _teachersLoading = true;
  List<LandingTeacher> _teachers = const <LandingTeacher>[];

  List<LandingTeacher> get _teacherItems => _teachers;

  bool get _isLandingDomain {
    final host = Uri.base.host.toLowerCase();
    return host == 'studio.example.invalid' || host == 'studio.example.invalid';
  }

  Future<void> _openAppPath(String path) async {
    final normalized = path.startsWith('/') ? path : '/$path';
    if (_isLandingDomain) {
      final target = environmentBoundFrontendRouteUri(
        frontendBaseUrl: ref.read(appConfigProvider).frontendBaseUrl,
        routePath: normalized,
        useHashRouting: false,
      );
      if (target != null) {
        final launched = await launchUrlString(
          target.toString(),
          mode: LaunchMode.platformDefault,
        );
        if (launched) return;
      }
    }
    if (!mounted) return;
    context.go(normalized);
  }

  String _authPathWithCheckoutRedirect(
    String authPath, {
    required bool includeCheckoutRedirect,
  }) {
    if (!includeCheckoutRedirect) return authPath;
    return Uri(
      path: authPath,
      queryParameters: const {'redirect': RoutePath.checkoutMembership},
    ).toString();
  }

  @override
  void initState() {
    super.initState();
    _scroll.addListener(() {
      setState(() => _offset = _scroll.offset.clamp(0.0, 400.0));
    });
    _load();
  }

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  void _load() {
    setState(() {
      _teachersLoading = true;
    });
    unawaited(_loadTeachers());
  }

  Future<void> _loadTeachers() async {
    List<LandingTeacher>? items;
    try {
      final teachers = await ref.read(teachersProvider.future);
      items = teachers.items;
    } catch (_) {}

    if (!mounted) return;
    setState(() {
      if (items != null) {
        _teachers = items;
      }
      _teachersLoading = false;
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final t = theme.textTheme;
    final isLightMode = theme.brightness == Brightness.light;
    final envInfo = ref.watch(envInfoProvider);
    final authState = ref.watch(authControllerProvider);
    final releasePolicy = ref.watch(learnerReleaseUiPolicyProvider);
    final hasEnvIssues = envInfo.hasIssues;
    final mediaQuery = MediaQuery.of(context);
    final size = mediaQuery.size;
    final alignX = _legacyAlignXForWidth(size.width);
    final focalX = _computeFocalFromLegacyAlign(
      alignX: alignX,
      viewportSize: size,
    );
    final pixelNudgeX = _pixelNudgeForWidth(size.width);
    final f = size.width >= 900 ? 0.20 : 0.14;
    final baseYOffset = size.width >= 900 ? -80.0 : -40.0;
    final y = baseYOffset - (_offset.clamp(0.0, 120.0)) * f;
    final topScrimOpacity = size.width >= 900 ? 0.30 : 0.34;
    final imgScale = size.width >= 1200
        ? 1.06
        : (size.width >= 900 ? 1.08 : 1.12);
    final logoSize = size.width >= 900 ? 160.0 : 140.0;
    final terminalLogoSize = math.min(
      logoSize,
      math.max(96.0, (size.width - 40) / 2.4),
    );
    final heroTopSpacing = size.width >= 900 ? 28.0 : 18.0;
    final showHeaderActions = size.width >= 360;

    final headerActions = <Widget>[
      if (showHeaderActions && authState.isAuthenticated) ...[
        TextButton(
          onPressed: () => _openAppPath(RoutePath.home),
          style: TextButton.styleFrom(
            foregroundColor: DesignTokens.buttonForegroundColor,
          ),
          child: const Text('Hem'),
        ),
        TextButton(
          onPressed: () => _openAppPath(RoutePath.profile),
          style: TextButton.styleFrom(
            foregroundColor: DesignTokens.buttonForegroundColor,
          ),
          child: const Text('Profil'),
        ),
      ] else if (showHeaderActions) ...[
        TextButton(
          onPressed: hasEnvIssues
              ? null
              : () => _openAppPath(
                  _authPathWithCheckoutRedirect(
                    RoutePath.login,
                    includeCheckoutRedirect: !releasePolicy.hideCheckout,
                  ),
                ),
          style: TextButton.styleFrom(
            foregroundColor: DesignTokens.buttonForegroundColor,
          ),
          child: const Text('Logga in'),
        ),
        TextButton(
          onPressed: hasEnvIssues
              ? null
              : () => _openAppPath(
                  _authPathWithCheckoutRedirect(
                    RoutePath.signup,
                    includeCheckoutRedirect: !releasePolicy.hideCheckout,
                  ),
                ),
          style: TextButton.styleFrom(
            foregroundColor: DesignTokens.buttonForegroundColor,
          ),
          child: const Text('Skapa konto'),
        ),
      ],
    ];

    return AppScaffold(
      title: '',
      disableBack: true,
      showHomeAction: false,
      maxContentWidth: 1200,
      contentPadding: EdgeInsets.zero,
      useBasePage: false,
      logoSize: 0,
      actions: headerActions,
      background: Stack(
        fit: StackFit.expand,
        children: [
          FullBleedBackground(
            focalX: focalX,
            pixelNudgeX: pixelNudgeX,
            topOpacity: topScrimOpacity,
            yOffset: y,
            scale: imgScale,
            sideVignette: 0,
            overlayColor: isLightMode
                ? const Color(0xFFFFE2B8).withValues(alpha: 0.10)
                : null,
          ),
          if (!EffectsPolicyController.isSafe)
            const IgnorePointer(child: _ParticlesLayer()),
        ],
      ),
      body: ListView(
        controller: _scroll,
        padding: EdgeInsets.zero,
        children: [
          Center(
            key: const ValueKey<String>('landing-hero-section'),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 980),
              child: Padding(
                padding: const EdgeInsets.fromLTRB(20, 16, 20, 28),
                child: Column(
                  children: [
                    SizedBox(height: heroTopSpacing),
                    const SizedBox(height: 16),
                    const HeroHeading(
                      leading: 'Upptäck din andliga',
                      gradientWord: 'resa',
                    ),
                    const SizedBox(height: 10),
                    MetaText(
                      releasePolicy.hideProServiceEconomy
                          ? 'Lär dig i din egen takt genom personliga kurser '
                                'och djupa lärdomar som följer din utveckling.'
                          : 'Lär dig av erfarna andliga lärare genom personliga kurser, '
                                'privata sessioner och djupa lärdomar som förändrar ditt liv.',
                      textAlign: TextAlign.center,
                      baseStyle: t.titleMedium?.copyWith(
                        height: 1.36,
                        letterSpacing: .2,
                      ),
                    ),
                    const SizedBox(height: 18),
                    SectionHeading(
                      'Börja idag',
                      textAlign: TextAlign.center,
                      baseStyle: t.titleLarge,
                      fontWeight: FontWeight.w700,
                    ),
                    const SizedBox(height: 8),
                    CompanySessionEntry(onOpen: _isLandingDomain ? () async {
                      final target = environmentBoundFrontendRouteUri(
                        frontendBaseUrl: ref.read(appConfigProvider).frontendBaseUrl,
                        routePath: MainMenuDestination.booking.location,
                      );
                      if (target != null) await launchUrlString(target.toString(), webOnlyWindowName: '_self');
                    } : null),
                    const SizedBox(height: 10),
                    GradientPillButton(
                      key: const ValueKey<String>('landing-hero-signup'),
                      label: 'Börja gratis som Nyfiken',
                      onPressed: hasEnvIssues
                          ? null
                          : () => _openAppPath(
                              _authPathWithCheckoutRedirect(
                                RoutePath.signup,
                                includeCheckoutRedirect:
                                    !releasePolicy.hideCheckout,
                              ),
                            ),
                    ),
                    const SizedBox(height: 10),
                    GradientPillButton(
                      key: const ValueKey<String>('landing-hero-login'),
                      label: 'Logga in',
                      onPressed: hasEnvIssues
                          ? null
                          : () => _openAppPath(
                              _authPathWithCheckoutRedirect(
                                RoutePath.login,
                                includeCheckoutRedirect:
                                    !releasePolicy.hideCheckout,
                              ),
                            ),
                    ),
                    const SizedBox(height: 10),
                    MetaText(
                      'Som nyfiken får du välja en live-lektion att vara med '
                      'på och en introkurs i månaden.',
                      textAlign: TextAlign.center,
                      baseStyle: t.bodyMedium,
                    ),
                    const SizedBox(height: 14),
                    _SocialProofRow(
                      items: releasePolicy.hideSubscriptionEconomy
                          ? const [
                              ('Svenska', 'kurser'),
                              ('I egen takt', 'lektioner'),
                              ('Trygg', 'lärmiljö'),
                            ]
                          : const [
                              ('Över 1000+', 'nöjda elever'),
                              ('Certifierade', 'lärare'),
                              ('Live', 'lektioner'),
                              ('Stort', 'kursutbud'),
                            ],
                    ),
                    const SizedBox(height: 28),
                  ],
                ),
              ),
            ),
          ),

          const CoursesShowcaseSection(
            key: ValueKey<String>('landing-intro-courses-section'),
            title: 'Introduktionskurser',
            desktop: CoursesShowcaseDesktop(columns: 3, rows: 1),
            useLandingContractsOnly: true,
            landingSource: LandingShowcaseSource.intro,
          ),

          if (!releasePolicy.hideTeacherStudioAdminEconomy)
            Center(
              key: const ValueKey<String>('landing-teachers-section'),
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 1100),
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(20, 12, 20, 24),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      SectionHeading(
                        'Lärare',
                        baseStyle: t.headlineSmall,
                        fontWeight: FontWeight.w800,
                      ),
                      const SizedBox(height: 6),
                      MetaText(
                        'Möt certifierade lärare.',
                        baseStyle: t.bodyLarge,
                      ),
                      const SizedBox(height: 10),
                      SingleChildScrollView(
                        scrollDirection: Axis.horizontal,
                        child: GlassCard(
                          padding: const EdgeInsets.all(12),
                          child: _teachersLoading
                              ? const Row(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    _TeacherCardSkeleton(),
                                    SizedBox(width: 12),
                                    _TeacherCardSkeleton(),
                                    SizedBox(width: 12),
                                    _TeacherCardSkeleton(),
                                  ],
                                )
                              : _teacherItems.isEmpty
                              ? const Center(
                                  child: MetaText('Inga lärare ännu.'),
                                )
                              : Row(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    for (
                                      var index = 0;
                                      index < _teacherItems.length;
                                      index++
                                    ) ...[
                                      if (index > 0) const SizedBox(width: 12),
                                      _TeacherCardData(
                                        teacher: _teacherItems[index],
                                      ),
                                    ],
                                  ],
                                ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),

          Center(
            key: const ValueKey<String>('landing-free-entry-section'),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 620),
              child: Padding(
                padding: const EdgeInsets.fromLTRB(20, 22, 20, 44),
                child: Card(
                  color: Colors.white.withValues(alpha: .18),
                  surfaceTintColor: Colors.transparent,
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(18),
                    side: BorderSide(
                      color: Colors.white.withValues(alpha: .22),
                    ),
                  ),
                  child: Padding(
                    padding: const EdgeInsets.fromLTRB(24, 28, 24, 28),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      crossAxisAlignment: CrossAxisAlignment.center,
                      children: [
                        SectionHeading(
                          releasePolicy.hideSubscriptionEconomy
                              ? 'Börja utan kostnad'
                              : 'Är du bara nyfiken eller vill du bli medlem direkt?',
                          baseStyle: t.titleLarge,
                          fontWeight: FontWeight.w700,
                          maxLines: null,
                          overflow: TextOverflow.visible,
                          textAlign: TextAlign.center,
                        ),
                        const SizedBox(height: 12),
                        MetaText(
                          releasePolicy.hideSubscriptionEconomy
                              ? 'Börja gratis som Nyfiken — en '
                                    'introduktionskurs i taget och en '
                                    'live-lektion.'
                              : 'Börja gratis som Nyfiken — en '
                                    'introduktionskurs i taget och en '
                                    'live-lektion. Eller bli medlem direkt '
                                    'och få tillgång till allt.',
                          baseStyle: t.bodyMedium,
                          textAlign: TextAlign.center,
                        ),
                        const SizedBox(height: 24),
                        GradientButton(
                          key: const ValueKey<String>(
                            'landing-membership-signup',
                          ),
                          onPressed: hasEnvIssues
                              ? null
                              : () => _openAppPath(
                                  _authPathWithCheckoutRedirect(
                                    RoutePath.signup,
                                    includeCheckoutRedirect:
                                        !releasePolicy.hideCheckout,
                                  ),
                                ),
                          borderRadius: BorderRadius.circular(999),
                          padding: const EdgeInsets.symmetric(
                            horizontal: 28,
                            vertical: 16,
                          ),
                          child: Text(
                            'Skapa konto',
                            textAlign: TextAlign.center,
                            style: t.titleMedium?.copyWith(
                              color: DesignTokens.buttonForegroundColor,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ),
          Padding(
            key: const ValueKey<String>('landing-terminal-logo'),
            padding: const EdgeInsets.fromLTRB(20, 20, 20, 0),
            child: Center(
              child: AppLogo(size: terminalLogoSize, applyTopSafeArea: false),
            ),
          ),
          const Column(
            key: ValueKey<String>('landing-legal-footer'),
            mainAxisSize: MainAxisSize.min,
            children: [
              LegalLinks(includeBottomSafePadding: false),
              CookieSettingsLink(),
            ],
          ),
          SizedBox(
            key: const ValueKey<String>('landing-bottom-safe-area-spacer'),
            height: math.max(16.0, mediaQuery.padding.bottom),
          ),
        ],
      ),
    );
  }

  double _legacyAlignXForWidth(double width) {
    if (width >= 1200) return -0.84;
    if (width >= 900) return -0.82;
    return -0.78;
  }

  double _computeFocalFromLegacyAlign({
    required double alignX,
    required Size viewportSize,
  }) {
    if (viewportSize.width <= 0 || viewportSize.height <= 0) {
      return 0.5;
    }
    final coverScale = math.max(
      viewportSize.width / _backgroundImageSize.width,
      viewportSize.height / _backgroundImageSize.height,
    );
    if (!coverScale.isFinite || coverScale <= 0) {
      return 0.5;
    }
    final sourceWidth = viewportSize.width / coverScale;
    final targetX =
        _backgroundImageSize.width / 2 +
        alignX * (_backgroundImageSize.width - sourceWidth) / 2;
    return (targetX / _backgroundImageSize.width).clamp(0.0, 1.0);
  }

  double _pixelNudgeForWidth(double width) {
    if (width >= 1200) return -2.0;
    if (width >= 900) return -3.0;
    return -4.0;
  }
}

/* ---------- Local UI components ---------- */

class _ParticlesLayer extends StatefulWidget {
  const _ParticlesLayer();

  @override
  State<_ParticlesLayer> createState() => _ParticlesLayerState();
}

class _ParticlesLayerState extends State<_ParticlesLayer>
    with SingleTickerProviderStateMixin {
  late final AnimationController _c;
  final _rnd = math.Random();
  final _points = <Offset>[];

  @override
  void initState() {
    super.initState();
    _c = AnimationController(vsync: this, duration: const Duration(seconds: 6))
      ..repeat();
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return RepaintBoundary(
      child: AnimatedBuilder(
        animation: _c,
        builder: (context, _) {
          final size = MediaQuery.of(context).size;
          if (_points.isEmpty) {
            for (var i = 0; i < 60; i++) {
              _points.add(
                Offset(
                  _rnd.nextDouble() * size.width,
                  _rnd.nextDouble() * size.height * .7,
                ),
              );
            }
          }
          return CustomPaint(painter: _ParticlesPainter(_points, _c.value));
        },
      ),
    );
  }
}

class _ParticlesPainter extends CustomPainter {
  final List<Offset> points;
  final double t;
  _ParticlesPainter(this.points, this.t);

  @override
  void paint(Canvas canvas, Size size) {
    final p = Paint()
      ..color = const Color(0xFFFFFFFF).withValues(alpha: .10)
      ..maskFilter = EffectsPolicyController.isSafe
          ? null
          : const MaskFilter.blur(BlurStyle.normal, 2);

    for (var i = 0; i < points.length; i++) {
      final o = points[i];
      final dy = math.sin((t * 2 * math.pi) + i) * 0.6; // flyter sakta
      canvas.drawCircle(Offset(o.dx, o.dy + dy), 1.5, p);
    }
  }

  @override
  bool shouldRepaint(covariant _ParticlesPainter oldDelegate) =>
      oldDelegate.t != t;
}

class _SocialProofRow extends StatelessWidget {
  final List<(String, String)> items;
  const _SocialProofRow({required this.items});

  @override
  Widget build(BuildContext context) {
    final styleA = Theme.of(context).textTheme.labelLarge?.copyWith(
      color: DesignTokens.headingTextColor,
      fontWeight: FontWeight.w800,
    );
    final styleB = Theme.of(context).textTheme.labelLarge?.copyWith(
      color: DesignTokens.headingTextColor.withValues(alpha: 0.7),
      fontWeight: FontWeight.w600,
    );

    return LayoutBuilder(
      builder: (context, constraints) {
        final itemMaxWidth = constraints.maxWidth.isFinite
            ? constraints.maxWidth
            : double.infinity;
        return Wrap(
          spacing: 22,
          runSpacing: 10,
          alignment: WrapAlignment.center,
          children: items
              .map(
                (e) => ConstrainedBox(
                  constraints: BoxConstraints(maxWidth: itemMaxWidth),
                  child: Text.rich(
                    TextSpan(
                      children: [
                        TextSpan(text: e.$1, style: styleA),
                        TextSpan(text: ' ${e.$2}', style: styleB),
                      ],
                    ),
                    textAlign: TextAlign.center,
                    softWrap: true,
                  ),
                ),
              )
              .toList(),
        );
      },
    );
  }
}

const double _teacherCardWidth = 230;
const double _teacherCardSkeletonHeight = 180;

class _TeacherCardSkeleton extends StatelessWidget {
  const _TeacherCardSkeleton();

  @override
  Widget build(BuildContext context) {
    return ClipRRect(
      borderRadius: BorderRadius.circular(20),
      child: Container(
        width: _teacherCardWidth,
        height: _teacherCardSkeletonHeight,
        color: Colors.white.withValues(alpha: .30),
      ),
    );
  }
}

class _TeacherCardData extends StatelessWidget {
  final LandingTeacher teacher;
  const _TeacherCardData({required this.teacher});
  @override
  Widget build(BuildContext context) {
    final userId = teacher.id;
    final name = teacher.displayName;
    final avatar = teacher.avatarUrl;
    final bio = teacher.bio ?? '';
    return SizedBox(
      width: _teacherCardWidth,
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          onTap: userId.isEmpty
              ? null
              : () => context.goNamed(
                  AppRoute.teacherProfile,
                  pathParameters: {'id': userId},
                ),
          borderRadius: BorderRadius.circular(20),
          child: ClipRRect(
            borderRadius: BorderRadius.circular(20),
            child: EffectsBackdropFilter(
              sigmaX: 12,
              sigmaY: 12,
              child: Container(
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: .86),
                  border: Border.all(color: Colors.transparent),
                  borderRadius: BorderRadius.circular(20),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        AppAvatar(url: avatar, size: 56),
                        const SizedBox(width: 12),
                        Flexible(
                          child: TeacherNameText(
                            name,
                            baseStyle: Theme.of(context).textTheme.titleMedium,
                            fontWeight: FontWeight.w800,
                            color: DesignTokens.bodyTextColor,
                            maxLines: 2,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 12),
                    if (bio.isNotEmpty)
                      Text(
                        bio,
                        style:
                            (Theme.of(context).textTheme.bodySmall ??
                                    const TextStyle(fontSize: 13))
                                .copyWith(
                                  color: const Color(0xFF2A2A2A),
                                  height: 1.25,
                                ),
                        maxLines: 3,
                        overflow: TextOverflow.ellipsis,
                      ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
