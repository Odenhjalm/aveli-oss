import 'package:aveli/core/routing/app_router.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  String? resolve(String base, {String platform = '/', bool web = true}) =>
      resolveInitialCredentialVerifyLocation(
        isWeb: web,
        platformRouteName: platform,
        baseUri: Uri.parse(base),
      );

  test('a cold path or hash link keeps the verification number', () {
    expect(
      resolve('https://app.example/diplom/AV-2026-1'),
      '/diplom/AV-2026-1',
    );
    expect(
      resolve('https://app.example/#/diplom/AV-2026-1?source=shared'),
      '/diplom/AV-2026-1?source=shared',
    );
    expect(
      resolve('https://app.example/', platform: '/diplom/AV-2026-2'),
      '/diplom/AV-2026-2',
    );
  });

  test(
    'another hash route never resolves to the hosting verification path',
    () {
      expect(
        resolve('https://app.example/diplom/AV-2026-1#/classrooms/42'),
        isNull,
      );
    },
  );

  test('missing number and neighbouring routes are not verification', () {
    for (final path in [
      '/diplom',
      '/diplom/',
      '/diplom/a/extra',
      '/assessment/a',
    ]) {
      expect(resolve('https://app.example$path'), isNull);
    }
    expect(resolve('https://app.example/diplom/AV-2026-1', web: false), isNull);
  });
}
