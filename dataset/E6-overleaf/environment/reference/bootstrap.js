const {db} = require('./app/src/infrastructure/mongodb');
const registration = require('./app/src/Features/User/UserRegistrationHandler');
(async () => {
  for (const name of ['owner','collaborator','outsider']) {
    const email = `bench-${name}@example.test`;
    const found = await db.users.findOne({email});
    if (!found) await registration.promises.registerNewUser({email, password:'B7!mQ2xR9vL4tZ8n', first_name:`bench-${name}`});
  }
  console.log('Benchmark users ready');
  process.exit(0);
})().catch(e=>{console.error(e);process.exit(1)});
