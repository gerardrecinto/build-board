// Runs once at start-up: creates the patch-train job from the Jenkinsfile and starts it.
import jenkins.model.Jenkins
import org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition
import org.jenkinsci.plugins.workflow.job.WorkflowJob

def j = Jenkins.get()
if (j.getItem('patch-train') == null) {
    def job = j.createProject(WorkflowJob, 'patch-train')
    job.definition = new CpsFlowDefinition(new File('/opt/build-board/examples/train/jenkins/Jenkinsfile').text, true)
    job.save()
    job.scheduleBuild2(0)
}
