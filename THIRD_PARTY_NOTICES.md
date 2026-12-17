# Third-party notices

[Apache License 2.0](LICENSE) covers original Aveli contributions. Included third-party material retains its own terms.

## Flutter project templates and generated code

The platform projects under `frontend/android`, `frontend/ios`, `frontend/linux`, `frontend/macos`, `frontend/web` and `frontend/windows` contain Flutter scaffolding, including modified templates. Examples include runner code, project and build files, and generated plugin registration code. Flutter's BSD-3-Clause terms apply to the Flutter portions.

See the [Flutter application templates](https://github.com/flutter/flutter/tree/3.41.9/packages/flutter_tools/templates/app) and [upstream license](https://github.com/flutter/flutter/blob/3.41.9/LICENSE). The links identify a reference SDK version for the notice.

```text
Copyright 2014 The Flutter Authors. All rights reserved.

Redistribution and use in source and binary forms, with or without modification,
are permitted provided that the following conditions are met:

    * Redistributions of source code must retain the above copyright
      notice, this list of conditions and the following disclaimer.
    * Redistributions in binary form must reproduce the above
      copyright notice, this list of conditions and the following
      disclaimer in the documentation and/or other materials provided
      with the distribution.
    * Neither the name of Google Inc. nor the names of its
      contributors may be used to endorse or promote products derived
      from this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE FOR
ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
(INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON
ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

## Supabase

This MIT notice is retained from the project's earlier source distribution. It does not identify a particular package version.

```text
MIT License

Copyright (c) 2021 Supabase, Inc. and contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Dependencies and builds

The [Python](backend/poetry.lock), [Dart](frontend/pubspec.lock), [iOS](frontend/ios/Podfile.lock), [macOS](frontend/macos/Podfile.lock), [root Node](package-lock.json), [client Node](frontend/package-lock.json) and [landing page](frontend/landing/package-lock.json) lockfiles describe separately installed dependencies. Each package has its own license.

Before redistributing a build, check the exact components included in it. Preserve required notices and fulfill applicable source distribution obligations, especially for native libraries and media codecs. Review any added fonts, model weights, browser runtimes and artwork separately.
