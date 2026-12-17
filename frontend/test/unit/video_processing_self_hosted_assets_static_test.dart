import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  const bridgePath = 'web/aveli_livekit_background_blur.js';
  const vendorRoot = 'web/vendor/mediapipe';
  const servedRoot = '/vendor/mediapipe/';
  const capturedBundleName = 'livekit_track_processors_0.7.2.js';
  const rebuiltBundleName = 'livekit_track_processors_0.7.2.aveli.js';
  const rebuiltModuleUrl = '/vendor/$rebuiltBundleName';
  const patchedModuleUrl =
      '/vendor/livekit_track_processors_0.8.2.aveli.9afe06c1.js';
  const previousPatchedModuleUrl =
      '/vendor/livekit_track_processors_0.8.2.aveli.68c5aa80.js';
  const singleFileModuleUrl =
      '/vendor/livekit_track_processors_0.8.2.aveli.95140398.js';
  const twentyMegabytes = 20 * 1024 * 1024;

  String bridgeSource() => File(bridgePath).readAsStringSync();

  String singleMatch(String source, String pattern) {
    final matches = RegExp(pattern).allMatches(source).toList();
    expect(matches, hasLength(1), reason: 'One match for $pattern');
    return matches.single.group(1)!;
  }

  String digestOf(File file) =>
      sha256.convert(file.readAsBytesSync()).toString();

  Map<String, dynamic> manifest() =>
      jsonDecode(File('$vendorRoot/MANIFEST.json').readAsStringSync())
          as Map<String, dynamic>;

  group('Video processing self-hosted MediaPipe assets', () {
    test('MODULE_URL loads Q1+Q2 with radius 4; earlier bundles stay', () {
      final source = bridgeSource();
      expect(
        singleMatch(source, r"var MODULE_URL = '([^']+)';"),
        patchedModuleUrl,
      );
      expect(File('web$patchedModuleUrl').existsSync(), isTrue);
      expect(File('web$previousPatchedModuleUrl').existsSync(), isTrue);
      expect(File('web$singleFileModuleUrl').existsSync(), isTrue);
      expect(File('web$rebuiltModuleUrl').existsSync(), isTrue);
      expect(File('web/vendor/$capturedBundleName').existsSync(), isTrue);
      expect(source, contains('rebuilt'));
    });

    test(
      'observed application and predecessor have separate immutable hashes',
      () {
        final active = File('web$patchedModuleUrl');
        expect(
          digestOf(active),
          '9afe06c122d0a136169a88d3792379b8f87e14ba029b94db3052995c8631e572',
        );
        final receipt =
            jsonDecode(
                  File(
                    'web${patchedModuleUrl.replaceAll('.js', '.manifest.json')}',
                  ).readAsStringSync(),
                )
                as Map<String, dynamic>;
        expect(receipt['entryUrl'], patchedModuleUrl);
        expect(
          receipt['patchSelection'],
          contains('012_background_calibration'),
        );
        expect(
          digestOf(File('web$previousPatchedModuleUrl')),
          '68c5aa8084960ecab9c4e065f25d28b651c9f2b3e1a32974271e3146eed11338',
        );
        expect(
          digestOf(File('web$singleFileModuleUrl')),
          '877b34e9009c26ca0d5fe8c44c081794db7bb5bc684f7ae1ea76e18ec24b7291',
        );
        expect(
          digestOf(
            File('web/vendor/livekit_track_processors_0.7.2.aveli.caa92a04.js'),
          ),
          'd36aa172d9d6caeae9d13b316399af894e2f4df857ccdda3d923d315c09e5613',
        );
      },
    );

    test('assetPaths is passed at the single BackgroundProcessor site', () {
      final source = bridgeSource();
      final constructions = 'module.BackgroundProcessor(processorOptions)'
          .allMatches(source);
      expect(constructions, hasLength(1));
      final assignment = source.indexOf('processorOptions.assetPaths = {');
      expect(assignment, greaterThan(0));
      expect(assignment, lessThan(constructions.single.start));
      expect(
        source,
        contains(
          'tasksVisionFileSet: MEDIAPIPE_ASSET_PATHS.tasksVisionFileSet',
        ),
      );
      expect(
        source,
        contains('modelAssetPath: MEDIAPIPE_ASSET_PATHS.modelAssetPath'),
      );
      expect(source, contains('assetPathsSelfHosted: true'));
    });

    test('both asset paths are same-origin and match MANIFEST.json', () {
      final source = bridgeSource();
      final fileSet = singleMatch(source, r"tasksVisionFileSet: '([^']+)'");
      final model = singleMatch(source, r"modelAssetPath:\s*'([^']+)'");
      expect(fileSet, startsWith(servedRoot));
      expect(model, startsWith(servedRoot));
      expect(source, isNot(contains('cdn.jsdelivr.net')));
      expect(source, isNot(contains('storage.googleapis.com')));

      final entries = <String, Map<String, dynamic>>{
        for (final entry in manifest()['files'] as List)
          (entry as Map<String, dynamic>)['path'] as String: entry,
      };
      expect(manifest()['tasksVisionFileSet'], fileSet);
      expect(manifest()['modelAssetPath'], model);

      final modelRelative = model.substring(servedRoot.length);
      final modelEntry = entries[modelRelative];
      expect(modelEntry, isNotNull, reason: 'model listed in MANIFEST.json');
      final modelFile = File('$vendorRoot/$modelRelative');
      expect(modelFile.existsSync(), isTrue);
      final modelDigest = digestOf(modelFile);
      expect(modelDigest, modelEntry!['sha256']);
      expect(
        modelRelative,
        endsWith('_${modelDigest.substring(0, 12)}.tflite'),
      );

      final fileSetRelative = fileSet.substring(servedRoot.length);
      for (final name in [
        'vision_wasm_internal.js',
        'vision_wasm_internal.wasm',
        'vision_wasm_nosimd_internal.js',
        'vision_wasm_nosimd_internal.wasm',
      ]) {
        final relative = '$fileSetRelative/$name';
        final entry = entries[relative];
        expect(entry, isNotNull, reason: '$relative listed in MANIFEST.json');
        final file = File('$vendorRoot/$relative');
        expect(file.existsSync(), isTrue, reason: '$relative exists');
        expect(digestOf(file), entry!['sha256'], reason: '$relative digest');
      }
    });

    test(
      'every vendored MediaPipe file is listed, verified and under 20 MB',
      () {
        final entries = manifest()['files'] as List;
        final listed = <String>{};
        for (final entry in entries.cast<Map<String, dynamic>>()) {
          final relative = entry['path'] as String;
          listed.add(relative);
          final file = File('$vendorRoot/$relative');
          expect(file.existsSync(), isTrue, reason: '$relative exists');
          expect(file.lengthSync(), entry['bytes'], reason: '$relative size');
          expect(file.lengthSync(), lessThan(twentyMegabytes));
          expect(digestOf(file), entry['sha256'], reason: '$relative digest');
          expect(entry['source'], isNotEmpty);
          expect(entry['fetchDate'], isNotEmpty);
        }
        final onDisk = Directory(vendorRoot)
            .listSync(recursive: true)
            .whereType<File>()
            .map(
              (file) => file.path
                  .replaceAll('\\', '/')
                  .substring('$vendorRoot/'.length),
            )
            .where((relative) => relative != 'MANIFEST.json')
            .where((relative) => !relative.split('/').last.startsWith('.'))
            .toSet();
        expect(onDisk, listed);
      },
    );
  });
}
