// Only the fixed internal metadata subrequest can supply the service token.
async function authorize(r) {
    const reply = await r.subrequest('/_metadata', {method:'GET', body:''});
    if (reply.status !== 200 || !/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(reply.responseText)) {
        r.return(403);
        return;
    }
    r.headersOut['X-Service-Token'] = 'Bearer ' + reply.responseText;
    r.return(204);
}
export default { authorize };
