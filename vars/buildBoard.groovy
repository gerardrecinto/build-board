// Jenkins shared library step for build-board. Put this repo (or a copy of vars/) in a
// shared library and call it from any module's Jenkinsfile:
//   @Library('build-board') _
//   buildBoard manifest: 'sdk/modules.json', out: 'board'
// A failed gate fails the build: the exit code of build-board is never swallowed.
def call(Map cfg = [:]) {
    String manifest = cfg.manifest ?: 'examples/modules.json'
    String out = cfg.out ?: 'board'
    String bb = cfg.bin ?: 'build-board'
    String minCov = cfg.minCoverage ? "--min-coverage ${cfg.minCoverage}" : ''
    sh "${bb} plan ${manifest}"
    // write the page first so a failing gate still leaves something to look at
    sh "${bb} report ${manifest} --out ${out}"
    archiveArtifacts artifacts: "${out}/index.html", fingerprint: true
    if (cfg.db) {
        sh "${bb} record ${manifest} --db ${cfg.db}"
    }
    sh "${bb} check ${manifest} ${minCov}"
}

// Which modules must rebuild for the files in this change. Works for Gerrit changes and
// Perforce changelists too: write the changed paths to a file and pass it as files.
def affected(String manifest, String files) {
    return sh(returnStdout: true, script: "build-board plan ${manifest} --files ${files}").trim().split('\n') as List
}
