import 'dart:async';

import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart' show RouteMatchList;
import 'package:aveli/l10n/app_localizations.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter/foundation.dart';
import 'dart:io' show Platform;

import 'package:aveli/core/bootstrap/boot_config.dart';
import 'package:aveli/core/bootstrap/boot_bridge.dart';
import 'package:aveli/core/bootstrap/cold_start_presentation.dart';
import 'package:aveli/core/bootstrap/boot_gate.dart';
import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/core/bootstrap/boot_palette.dart';
import 'package:aveli/core/bootstrap/native_boot_surface.dart';
import 'package:aveli/core/bootstrap/firebase_bootstrap.dart';
import 'package:aveli/core/bootstrap/supabase_bootstrap.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/env/env_resolver.dart';
import 'package:aveli/core/env/env_state.dart';
import 'package:aveli/core/guards/guard_context.dart';
import 'package:aveli/core/localization/canonical_runtime_locale.dart';
import 'package:aveli/core/observability/unhandled_error_reporter.dart';
import 'package:aveli/shared/utils/image_error_logger.dart';
import 'package:aveli/shared/utils/iphone_orientation_policy.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/consent/consent_banner.dart';
import 'package:aveli/features/gift_cards/presentation/advent_gift_notice.dart';
import 'package:aveli/core/consent/consent_identity_binding.dart';
import 'package:aveli/core/auth/identity_isolation_controller.dart';
import 'package:aveli/core/notifications/push_device_registrar.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/runtime/live_classroom_runtime_activation.dart';
import 'package:aveli/core/deeplinks/deep_link_service.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/home/application/home_player_startup_metrics.dart';
import 'package:aveli/features/home/home_entry_view_startup_trace.dart';
import 'package:aveli/shared/media/ambient/ambient_media_audio_runtime_bridge.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/ambient/ambient_media_player.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/widgets/learner_room_container.dart';

import 'shared/theme/light_theme.dart';
import 'shared/widgets/background_layer.dart';
import 'shared/widgets/env_banner.dart';
import 'core/routing/app_router.dart';
import 'shared/theme/controls.dart';
import 'shared/utils/l10n.dart';

String _appLifecycleValue(Object? value) {
  if (value == null) return 'null';
  if (value is String) {
    final escaped = value
        .replaceAll('\\', r'\\')
        .replaceAll('\r', r'\r')
        .replaceAll('\n', r'\n')
        .replaceAll('\t', r'\t')
        .replaceAll(' ', '_');
    return escaped.isEmpty ? '<empty>' : escaped;
  }
  return value.toString();
}

void _logAveliEditorLifecycle(String event, Map<String, Object?> fields) {
  if (!kDebugMode) return;
  final details = fields.entries
      .map((entry) => '${entry.key}=${_appLifecycleValue(entry.value)}')
      .join(' ');
  debugPrint('[AveliEditorLifecycle] event=$event $details');
}

void main() {
  final nativeBootFailed = ValueNotifier(false);
  var nativeBootActive = false;
  runZonedGuarded(
    () async {
      WidgetsFlutterBinding.ensureInitialized();
      captureInitialCheckoutLocation();

      final bootConfig = BootConfig.load();
      BootLog.init(bootId: bootConfig.bootId);
      final nativeApplication = ValueNotifier<Widget?>(null);
      final presentation = ColdStartPresentation(
        onDestinationPainted: kIsWeb ? () => BootBridge.contentReady() : null,
      );
      if (!kIsWeb) {
        nativeBootActive = true;
        runApp(
          NativeBootSurface(
            application: nativeApplication,
            destinationPainted: presentation,
            failed: nativeBootFailed,
            effectsPolicy: bootConfig.effectsPolicy,
          ),
        );
      }
      BootLog.event(
        'boot.bootstrap.config',
        {
          'bootstrap_version': bootConfig.bootstrapVersion,
          'renderer_mode': bootConfig.rendererMode,
          'effects_policy': bootConfig.effectsPolicy.name,
        },
        phase: BootPhase.nativeStartup,
        owner: 'app_bootstrap',
      );
      HomeEntryViewStartupTrace.resolveRuntimeActivation();
      HomeEntryViewStartupTrace.reportFrontendObservabilityConfigForBoot();

      if (kIsWeb) {
        WidgetsBinding.instance.deferFirstFrame();
        BootLog.event(
          'boot.render.first_frame_deferred',
          const <String, Object?>{},
          phase: BootPhase.nativeStartup,
          owner: 'app_bootstrap',
        );
      }

      final firebaseBootstrap = await initializeAveliFirebase();
      BootLog.event(
        'boot.bootstrap.firebase',
        {'status': firebaseBootstrap.status.name},
        phase: BootPhase.nativeStartup,
        owner: 'firebase_bootstrap',
        outcome: firebaseBootstrap.isReady ? 'ready' : 'failed',
      );
      if (firebaseBootstrap.isFailure) {
        Error.throwWithStackTrace(
          StateError('Firebase bootstrap failed before runApp'),
          firebaseBootstrap.stackTrace ?? StackTrace.current,
        );
      }

      FlutterError.onError = (details) {
        FlutterError.dumpErrorToConsole(details);
        reportUnhandledError(
          source: 'flutter_error',
          error: details.exception,
          stackTrace: details.stack,
        );
        if (!kReleaseMode) {
          debugPrint('FlutterError: ${details.exceptionAsString()}');
          debugPrint(details.stack?.toString() ?? 'No stack trace');
        }
      };
      PlatformDispatcher.instance.onError = (error, stackTrace) {
        reportUnhandledError(
          source: 'platform_dispatcher',
          error: error,
          stackTrace: stackTrace,
        );
        if (!kReleaseMode) {
          debugPrint('Uncaught platform error: $error');
          debugPrint(stackTrace.toString());
        }
        return false;
      };

      await _loadEnvFile();
      if (dotenv.isInitialized) {
      } else {
        debugPrint(
          'Dotenv not initialized; using runtime (process env) and dart-define values.',
        );
      }
      EnvResolver.debugLogResolved();

      final supabaseBootstrap = await initializeAveliSupabase();
      BootLog.event(
        'boot.bootstrap.supabase',
        {
          'status': supabaseBootstrap.status.name,
          'rest_root_reachable': supabaseBootstrap.restRootReachable,
          'rest_root_status_code': supabaseBootstrap.restRootStatusCode,
        },
        phase: BootPhase.nativeStartup,
        owner: 'supabase_bootstrap',
        outcome: supabaseBootstrap.isReady ? 'ready' : 'failed',
      );

      final betaFlags = EnvResolver.betaFlags;
      final rawBaseUrl = betaFlags.effectiveApiBaseUrl(EnvResolver.apiBaseUrl);
      final baseUrl = _resolveApiBaseUrl(rawBaseUrl);
      final rawPublicContentBaseUrl = EnvResolver.publicContentBaseUrl;
      final publicContentBaseUrl = _resolveApiBaseUrl(
        rawPublicContentBaseUrl.isEmpty ? baseUrl : rawPublicContentBaseUrl,
      );
      final subscriptionsEnabled = EnvResolver.subscriptionsEnabled;
      final frontendBaseUrl = EnvResolver.frontendUrl;
      final stripePublishableKey = EnvResolver.stripePublishableKey;
      final releasePosture = EnvResolver.releasePosture;
      final runtimeLabel = EnvResolver.runtimeLabel;
      final iosRuntime = EnvResolver.iosRuntime;
      final oauthRedirectWeb = EnvResolver.oauthRedirectWeb;
      final oauthRedirectMobile = EnvResolver.oauthRedirectMobile;

      final imageLoggingEnabled = EnvResolver.imageLoggingEnabled;
      final accountDeletionFrontendEnabled =
          EnvResolver.accountDeletionFrontendEnabled;
      final iphoneReadySwipeNavigationEnabled =
          EnvResolver.iphoneReadySwipeNavigationEnabled;
      final liveClassroomRuntimeEnabled =
          EnvResolver.liveClassroomRuntimeEnabled;
      final videoProcessingRuntimeEffectsEnabled =
          EnvResolver.videoProcessingRuntimeEffectsEnabled;

      if (kDebugMode) {
        debugPrint(
          'Env resolved apiBase=$baseUrl '
          'publicContentBase=$publicContentBaseUrl '
          'redirectWeb=$oauthRedirectWeb '
          'redirectMobile=$oauthRedirectMobile',
        );
      }

      final envValidation = EnvResolver.validateRequired();
      final missingKeys = envValidation.missingKeys;

      if (missingKeys.isNotEmpty) {
        debugPrint(
          'Missing required environment keys (${envValidation.mode.name}): ${missingKeys.join(', ')}. '
          '${kIsWeb ? 'Provide them via --dart-define/--dart-define-from-file for Flutter Web.' : 'Provide them via DOTENV_FILE (dotenv), process env, or --dart-define.'}',
        );
      }

      final envInfo = missingKeys.isEmpty
          ? envInfoOk
          : EnvInfo(status: EnvStatus.missing, missingKeys: missingKeys);

      if (kReleaseMode && baseUrl.startsWith('http://')) {
        debugPrint(
          'WARNING: API_BASE_URL is using HTTP in release. Use HTTPS for production.',
        );
      }
      BootLog.event(
        'boot.framework_ready',
        {
          'env_status': envInfo.status.name,
          'firebase_status': firebaseBootstrap.status.name,
          'supabase_status': supabaseBootstrap.status.name,
        },
        phase: BootPhase.nativeStartup,
        owner: 'app_bootstrap',
        outcome: 'ready',
      );
      BootLog.transition(
        from: 'dart_main_start',
        to: 'dart_run_app',
        phase: BootPhase.nativeStartup,
        owner: 'app_bootstrap',
      );
      final app = ColdStartPresentationScope(
        presentation: presentation,
        child: BootGate(
          config: bootConfig,
          child: ProviderScope(
            overrides: [
              envInfoProvider.overrideWith((ref) => envInfo),
              firebaseBootstrapStateProvider.overrideWithValue(
                firebaseBootstrap,
              ),
              supabaseBootstrapStateProvider.overrideWithValue(
                supabaseBootstrap,
              ),
              appConfigProvider.overrideWithValue(
                AppConfig(
                  apiBaseUrl: baseUrl,
                  publicContentBaseUrl: publicContentBaseUrl,
                  subscriptionsEnabled: subscriptionsEnabled,
                  frontendBaseUrl: frontendBaseUrl,
                  stripePublishableKey: stripePublishableKey,
                  releasePosture: releasePosture,
                  runtimeLabel: runtimeLabel,
                  iosRuntime: iosRuntime,
                  imageLoggingEnabled: imageLoggingEnabled,
                  accountDeletionFrontendEnabled:
                      accountDeletionFrontendEnabled,
                  iphoneReadySwipeNavigationEnabled:
                      iphoneReadySwipeNavigationEnabled,
                  betaFlags: betaFlags,
                ),
              ),
              liveClassroomRuntimeActivationProvider.overrideWithValue(
                liveClassroomRuntimeEnabled,
              ),
              videoProcessingRuntimeEffectsFeatureFlagProvider
                  .overrideWithValue(videoProcessingRuntimeEffectsEnabled),
              ambientMediaShellRenderBuilderProvider.overrideWithValue(
                (context, state) => const AmbientMediaPlayer(),
              ),
              ambientMediaRuntimeAuthGateProvider.overrideWith((ref) {
                return ref.watch(
                  authControllerProvider.select((state) => state.canEnterApp),
                );
              }),
              learnerRoomContainerCanEnterAppProvider.overrideWith((ref) {
                return ref.watch(
                  authControllerProvider.select((state) => state.canEnterApp),
                );
              }),
            ],
            child: const AveliApp(),
          ),
        ),
      );
      if (kIsWeb) {
        runApp(app);
      } else {
        nativeApplication.value = app;
        nativeBootActive = false;
      }
      BootLog.event(
        'boot.run_app_complete',
        const <String, Object?>{},
        phase: BootPhase.nativeStartup,
        owner: 'app_bootstrap',
        outcome: 'complete',
      );
    },
    (error, stackTrace) {
      if (nativeBootActive) nativeBootFailed.value = true;
      reportUnhandledError(
        source: 'zone',
        error: error,
        stackTrace: stackTrace,
      );
      if (!kReleaseMode) {
        debugPrint('Zoned error: $error');
        debugPrint(stackTrace.toString());
      }
    },
  );
}

String _resolveApiBaseUrl(String url) {
  if (url.isEmpty) {
    return url;
  }
  final parsed = Uri.tryParse(url);
  if (parsed == null || parsed.host.isEmpty) {
    return url;
  }
  if (kIsWeb) {
    const loopbackHosts = {'0.0.0.0', '127.0.0.1'};
    if (loopbackHosts.contains(parsed.host)) {
      return parsed.replace(host: 'localhost').toString();
    }
    return url;
  }
  const loopbackHosts = {'localhost', '127.0.0.1', '0.0.0.0'};
  if (Platform.isAndroid && loopbackHosts.contains(parsed.host)) {
    return parsed.replace(host: '10.0.2.2').toString();
  }
  if (Platform.isIOS && parsed.host == '0.0.0.0') {
    return parsed.replace(host: '127.0.0.1').toString();
  }
  return url;
}

Future<void> _loadEnvFile() async {
  const fileName = String.fromEnvironment('DOTENV_FILE', defaultValue: '');
  if (kIsWeb) {
    debugPrint(
      'Skipping dotenv load on web (compile-time dart-define only). '
      'Use --dart-define-from-file for local dev.',
    );
    return;
  }
  if (fileName.isEmpty) {
    debugPrint(
      'No DOTENV_FILE provided; relying on process env and dart-define.',
    );
    return;
  }
  try {
    await dotenv.load(fileName: fileName);
  } catch (error) {
    throw StateError(
      'Selected DOTENV_FILE=$fileName could not be loaded. '
      'Ensure it is declared under flutter.assets and exists locally. ($error)',
    );
  }
}

class AveliApp extends ConsumerWidget {
  const AveliApp({super.key});

  @visibleForTesting
  static bool hasStartupDestination(RouteMatchList destination) =>
      destination.isError ||
      (destination.matches.isNotEmpty &&
          destination.uri.path != RoutePath.boot);

  static final GlobalKey<ScaffoldMessengerState> _messengerKey =
      GlobalKey<ScaffoldMessengerState>();

  static final ThemeData _appTheme = () {
    final baseTheme = buildLightTheme();
    return baseTheme.copyWith(
      radioTheme: cleanRadioThemeForScheme(baseTheme.colorScheme),
    );
  }();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final envInfo = ref.watch(envInfoProvider);
    final themeData = _appTheme;
    if (envInfo.hasIssues) {
      return _FailClosedEnvironmentApp(themeData: themeData);
    }

    ref.watch(identityIsolationBindingProvider);
    ref.watch(consentIdentityBindingProvider);

    final cfg = ref.watch(appConfigProvider);
    ImageErrorLogger.enabled = cfg.imageLoggingEnabled;
    final deepLinks = ref.watch(deepLinkServiceProvider);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      deepLinks.init();
    });

    void registerPushWhenHomeReady() {
      final auth = ref.read(authControllerProvider);
      final homeReady = ref.read(
        homePlayerStartupMetricsProvider.select(
          (state) => state.shouldRenderDashboardPayloads,
        ),
      );
      if (auth.hasStoredToken && auth.canEnterApp && homeReady) {
        unawaited(
          ref.read(pushDeviceRegistrarProvider).registerCurrentDevice(),
        );
      }
    }

    ref.listen<bool>(
      authControllerProvider.select(
        (state) => state.hasStoredToken && state.canEnterApp,
      ),
      (previous, next) {
        if (next) {
          registerPushWhenHomeReady();
        }
      },
    );
    ref.listen<bool>(
      homePlayerStartupMetricsProvider.select(
        (state) => state.shouldRenderDashboardPayloads,
      ),
      (previous, next) {
        if (next) {
          registerPushWhenHomeReady();
        }
      },
    );
    ref.listen<bool>(
      authControllerProvider.select((state) => state.canEnterApp),
      (previous, next) {
        if (next) {
          return;
        }
        ref
            .read(ambientMediaRuntimeControllerProvider.notifier)
            .disposeForAuthLoss();
      },
    );
    ref.listen<AsyncValue<AuthHttpEvent>>(authHttpEventsProvider, (
      previous,
      next,
    ) {
      final router = ref.read(appRouterProvider);
      next.whenData((event) {
        if (event == AuthHttpEvent.sessionExpired &&
            isPublicOfferLocationForSessionExpiry(
              router.routeInformationProvider.value.uri,
            )) {
          ref.invalidate(specialOfferPackageViewProvider);
          return;
        }
        final messenger = _messengerKey.currentState;
        final message = switch (event) {
          AuthHttpEvent.sessionExpired =>
            'Sessionen har gått ut. Logga in igen.',
          AuthHttpEvent.forbidden =>
            'Du saknar behörighet för den här åtgärden.',
        };
        if (messenger != null) {
          messenger.hideCurrentSnackBar();
          messenger.showSnackBar(
            SnackBar(
              content: Text(message),
              behavior: SnackBarBehavior.floating,
            ),
          );
        }

        final locationUri = router.routeInformationProvider.value.uri;
        switch (event) {
          case AuthHttpEvent.sessionExpired:
            if (locationUri.path != RoutePath.login) {
              final redirectTarget = locationUri.toString().isEmpty
                  ? RoutePath.home
                  : locationUri.toString();
              router.goNamed(
                AppRoute.login,
                queryParameters: {'redirect': redirectTarget},
              );
            }
            break;
          case AuthHttpEvent.forbidden:
            const restricted = {
              RoutePath.admin,
              RoutePath.adminOperators,
              RoutePath.adminUsers,
              RoutePath.adminMedia,
              RoutePath.adminSettings,
              RoutePath.teacherHome,
              RoutePath.teacherEditor,
              RoutePath.studio,
            };
            final editorRelatedRoute =
                locationUri.path == RoutePath.teacherEditor ||
                locationUri.path == RoutePath.studio ||
                locationUri.path.startsWith('${RoutePath.teacherEditor}/') ||
                locationUri.path.startsWith('${RoutePath.studio}/');
            final restrictedRoute = restricted.contains(locationUri.path);
            _logAveliEditorLifecycle(
              'auth_http.forbidden_received',
              <String, Object?>{
                'currentRoute': locationUri.toString(),
                'currentPath': locationUri.path,
                'editorRelatedRoute': editorRelatedRoute,
                'restrictedRoute': restrictedRoute,
                'willRedirectHome': restrictedRoute,
              },
            );
            if (restricted.contains(locationUri.path)) {
              _logAveliEditorLifecycle(
                'auth_http.forbidden_redirect',
                <String, Object?>{
                  'fromRoute': locationUri.toString(),
                  'toRouteName': AppRoute.home,
                  'editorRelatedRoute': editorRelatedRoute,
                },
              );
              router.goNamed(AppRoute.home);
            }
            break;
        }
      });
    });

    final router = ref.watch(appRouterProvider);
    ref.watch(ambientMediaAudioRuntimeBridgeProvider);

    return ValueListenableBuilder<RouteInformation>(
      valueListenable: router.routeInformationProvider,
      builder: (context, routeInfo, _) {
        final guardContext = GuardContextResolver.fromUri(routeInfo.uri);
        final envInfo = ref.watch(envInfoProvider);

        return MaterialApp.router(
          debugShowCheckedModeBanner: false,
          onGenerateTitle: (context) => context.l10n.appTitle,
          theme: themeData,
          themeMode: ThemeMode.light,
          localizationsDelegates: const [
            ...AppLocalizations.localizationsDelegates,
          ],
          locale: kCanonicalRuntimeLocale,
          supportedLocales: kCanonicalRuntimeSupportedLocales,
          localeListResolutionCallback: resolveCanonicalRuntimeLocale,
          scrollBehavior: const AveliScrollBehavior(),
          scaffoldMessengerKey: _messengerKey,
          routerConfig: router,
          builder: (context, child) {
            if (child == null) return const SizedBox.shrink();
            final shouldMountEnvBanner =
                guardContext == GuardContext.appCore && envInfo.hasIssues;

            return AveliPhoneOrientationGate(
              child: Stack(
                fit: StackFit.expand,
                children: [
                  ColdStartDestinationProbe(
                    changes: router.routerDelegate,
                    hasDestination: () => hasStartupDestination(
                      router.routerDelegate.currentConfiguration,
                    ),
                    child: AppBackground(child: child),
                  ),
                  if (shouldMountEnvBanner) const EnvBanner(),
                  const ConsentBanner(),
                  ListenableBuilder(
                    listenable: router.routerDelegate,
                    builder: (_, _) => hasStartupDestination(
                      router.routerDelegate.currentConfiguration,
                    )
                        ? AdventGiftNotice(
                            onBrowse: () => router.push(RoutePath.giftPackages),
                          )
                        : const SizedBox.shrink(),
                  ),
                ],
              ),
            );
          },
        );
      },
    );
  }
}

class _FailClosedEnvironmentApp extends StatelessWidget {
  const _FailClosedEnvironmentApp({required this.themeData});

  final ThemeData themeData;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: themeData,
      themeMode: ThemeMode.light,
      localizationsDelegates: const [
        ...AppLocalizations.localizationsDelegates,
      ],
      locale: kCanonicalRuntimeLocale,
      supportedLocales: kCanonicalRuntimeSupportedLocales,
      localeListResolutionCallback: resolveCanonicalRuntimeLocale,
      home: const ColdStartDestinationProbe(
        child: Scaffold(
          backgroundColor: BootPalette.light,
          body: Stack(
            fit: StackFit.expand,
            children: [
              ColoredBox(color: BootPalette.light),
              EnvBanner(),
            ],
          ),
        ),
      ),
    );
  }
}

class AveliScrollBehavior extends MaterialScrollBehavior {
  const AveliScrollBehavior();

  @override
  ScrollPhysics getScrollPhysics(BuildContext context) {
    final platform = getPlatform(context);
    if (platform == TargetPlatform.iOS || platform == TargetPlatform.android) {
      return const BouncingScrollPhysics(
        parent: AlwaysScrollableScrollPhysics(),
      );
    }
    return const ClampingScrollPhysics();
  }

  @override
  Set<PointerDeviceKind> get dragDevices => {
    PointerDeviceKind.touch,
    PointerDeviceKind.mouse,
    PointerDeviceKind.trackpad,
    PointerDeviceKind.stylus,
  };
}
