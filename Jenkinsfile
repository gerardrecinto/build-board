// Pipeline for build-board itself. It loads vars/buildBoard.groovy directly; a team would
// put that file in a shared library and call it as `buildBoard manifest: ...`.
pipeline {
  agent { docker { image 'python:3.12-slim' } }
  options { timeout(time: 15, unit: 'MINUTES'); timestamps() }
  stages {
    stage('Install') { steps { sh 'pip install --quiet -e ".[dev]"' } }
    stage('Test') { steps { sh 'python -m pytest -q' } }
    stage('Module plan, in parallel') {
      parallel {
        stage('SDK board')      { steps { sh 'build-board plan examples/modules.json' } }
        stage('Accelerator SDK') { steps { sh 'build-board plan examples/accel/accel.json' } }
        stage('Firmware SDK')    { steps { sh 'build-board plan examples/firmware/firmware.json' } }
      }
    }
    stage('Gate the firmware SDK') {
      steps { script { load('vars/buildBoard.groovy').call(manifest: 'examples/firmware/firmware.json', out: 'board', db: 'builds.db') } }
    }
  }
  post { always { archiveArtifacts artifacts: 'board/**,builds.db', allowEmptyArchive: true } }
}
