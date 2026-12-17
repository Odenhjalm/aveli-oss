export 'authenticated_download_platform_stub.dart'
    if (dart.library.html) 'authenticated_download_platform_web.dart'
    if (dart.library.io) 'authenticated_download_platform_io.dart';
