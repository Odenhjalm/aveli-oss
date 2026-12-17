import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'local_background_setup_stub.dart'
    if (dart.library.js_interop) 'local_background_setup_web.dart'
    as platform;
import 'local_background_setup_types.dart';

export 'local_background_setup_types.dart';

final localBackgroundSetupProvider = Provider<LocalBackgroundSetup>(
  (ref) => platform.createLocalBackgroundSetup(),
);
