import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'connect_account_repository.dart';

final connectAccountRepositoryProvider = Provider<ConnectAccountRepository>((
  ref,
) {
  ref.watch(authSessionScopeProvider.select((s) => s.cacheKey));
  return ConnectAccountRepository(ref.watch(apiClientProvider).raw);
});
typedef ConnectExternalLinkLauncher = Future<bool> Function(Uri uri);
final connectExternalLinkLauncherProvider =
    Provider<ConnectExternalLinkLauncher>(
      (ref) =>
          (uri) => launchUrl(uri, mode: LaunchMode.externalApplication),
    );
