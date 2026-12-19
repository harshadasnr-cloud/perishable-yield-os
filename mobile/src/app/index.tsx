import { Redirect } from 'expo-router';

/** Start directly at the existing customer discovery home. */
export default function IndexRoute() {
  return <Redirect href="/home" />;
}
