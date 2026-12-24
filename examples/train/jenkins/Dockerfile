# A throwaway Jenkins with one job that runs the patch train demo. For trying it out, not for production.
FROM jenkins/jenkins:lts-jdk21
USER root
RUN apt-get update -q && apt-get install -yq --no-install-recommends gcc libc6-dev python3 python3-venv && rm -rf /var/lib/apt/lists/*
USER jenkins
ENV JAVA_OPTS="-Djenkins.install.runSetupWizard=false"
RUN jenkins-plugin-cli --plugins workflow-aggregator timestamper
COPY --chown=jenkins . /opt/build-board
COPY examples/train/jenkins/job.groovy /usr/share/jenkins/ref/init.groovy.d/job.groovy
