import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/env/env_resolver.dart';

class MvpAppConfig {
  const MvpAppConfig({
    required this.baseUrl,
    this.betaFlags = const AveliBetaFlags.failClosed(),
  });

  final String baseUrl;
  final AveliBetaFlags betaFlags;

  factory MvpAppConfig.auto() {
    final betaFlags = EnvResolver.betaFlags;
    return MvpAppConfig(
      baseUrl: betaFlags.effectiveApiBaseUrl(resolveBaseUrl()),
      betaFlags: betaFlags,
    );
  }

  static String resolveBaseUrl() {
    final env = const String.fromEnvironment('MVP_BASE_URL');
    if (env.isNotEmpty) {
      return env;
    }
    return EnvResolver.apiBaseUrl;
  }
}
