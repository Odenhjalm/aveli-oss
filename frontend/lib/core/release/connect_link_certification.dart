import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/core/env/app_config.dart';

const connectIosLinkCertified = false;
final connectExternalLinkAllowedProvider = Provider<bool>(
  (ref) =>
      !ref.watch(appConfigProvider).isIosOrientedRuntime ||
      connectIosLinkCertified,
);
